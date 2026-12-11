//! The tail the controller runs after squash-merging a worker's PR: tear
//! the workspace down, delete the branch local and remote, fast-forward the
//! primary checkout. The contract is `--help` below.

use lane::git_origin::{default_branch, origin_slug};
use lane::herdr::{self, Agent};
use lane::runner::{on_path, quiet_code_bounded, quiet_ok, quiet_stderr_ok, quiet_stdout, status_bounded};
use lane::sessions::{self, in_tree};
use lane::worktree::{self, Worktrees};
use lane::worktree_files::{CACHE_DIRS, DirtyKind, WorktreeFiles, collapse_nested_worktrees, first_names, names_shown};
use lane::{safe_print, safe_println};
use std::env;
use std::io::IsTerminal;
use std::path::Path;
use std::process::ExitCode;
use std::time::Duration;

const HELP: &str = r#"The tail the controller runs after squash-merging a worker's PR: tear the
workspace down, delete the branch local and remote, fast-forward the primary
checkout. This runs after the merge has already happened, and it refuses any
branch the tracker does not report as merged unless --force.

  merge-cleanup [--repo <path>] <branch|PR number|PR URL> [--force] [--discard] [--keep-e2e-artifacts] [--unlock-agent <id>] [--dry-run] [--quiet]
  merge-cleanup --sweep [--root <dir>] [--yes] [--dry-run]
  merge-cleanup --reap [--repo <path>] [--yes] [--dry-run]

--dry-run on this form first names what would block the workspace's
removal, one "blocker: <category> <detail>" line per category — live-session,
modified, untracked, ignored, scratch (ignored files under .scratch/) or
unreadable — or "blockers: none". It prints them before the merged check, so
a worker can run it at PR-up, while the branch is still unmerged.

--quiet prints only the actions taken, refusals and errors: no skipped-step
lines, no pruning or fast-forward lines, no git output on stdout, and no
stale report.

After the fast-forward, in the skills repo's primary checkout (the one holding
flow/lane-install.sh), it rebuilds the lane binaries when flow/lane changed
since the recorded build, and installs the audits' locked tools: `uv sync
--locked` when uv.lock differs from the one last installed there, `npm ci`
when package-lock.json does, each on its own. The record is a copy of the
lockfile inside the installed tree (.venv, node_modules), written only after
that install succeeds, so a missing tree installs again. A failed install is
reported with the tool's output, is retried by the next run and does not fail
the cleanup. Concurrent runs install one at a time, and one that has to wait
says so. --dry-run installs nothing; --quiet still prints that wait and an
install that ran or failed.

--sweep walks every git repo one level under <dir> (default ~/src), prints
the merged local branches it would clean — each with what proved it merged,
how many commits sit past that proof (0 is healthy), and the modified,
untracked, ignored and cache file counts of the worktree holding it — and
asks before touching anything: --yes answers for you, --dry-run never asks.
Then it runs the same six steps for each and prints a summary table with the
same count.

--reap cleans up one repo's own implement-* workspaces — the linked worktrees
under <repo>/.claude/worktrees/ holding a branch named implement-*, and
nothing else on the machine: the --repo path, else the repo holding the cwd.
Each goes through the single-branch form above unchanged, so a branch the
tracker does not report merged (bar the closed-ticket, no-commit-ahead branch
described below), a worktree holding work and a live session each refuse
exactly as they do there. It prints one line per workspace with
its disposition, and a summary count. Unlike the two forms above, it is a
dry run by default: it removes nothing without --yes, and it has
no --discard and no --force to override a refusal with — a workspace those
guards refuse is named and skipped, which is the point of it. The workspace
this run's own directory is in is skipped the same way.

A linked worktree with modified, untracked or ignored files is never removed
— bar an ignored directory holding no file at all, which loses nothing and is
covered below. The single-branch form refuses, naming them, and
--discard removes it anyway (--force only skips the merged check); --sweep
lists it "dirty, not removed" even with --yes. Ignored files include every
ignored name except .scratch/ on a landed branch (below) and the regenerable
caches: an ignored entry is one only when a path component of it is named
{cache_names} and, unless that component is the
entry itself, that directory's own .gitignore is `*`. Both are required: a `*`
.gitignore alone makes nothing a cache. A cache never refuses — it is removed with the
worktree, and its count and first names are printed as cache file(s), distinct
from the ignored file(s) count above: the two never share a label, so a name
Chris approved losing under one count is never misread as counted by the
other. The list is fixed on purpose: an unknown ignored name is kept, since
a wrongly kept cache costs a --discard and a discarded note cannot be undone.
The single-branch refusal over an ignored name outside .scratch/ names the
standing fix: the `**Discardable**:` line below.

.scratch/ is evidence only until the branch lands (#1699). Once the branch is
confirmed merged (the check above; --force and a no-commit branch do not
count), its ignored files are discarded without --discard, and the output
lists "discarding <n> scratch file(s)" with each file on its own line
(nested worktrees collapsed to one entry). Before that, .scratch/ is a
refusal and a --dry-run "scratch" blocker, as any ignored file is.

A repo may declare more ignored paths discardable (#1326): a line of its
primary checkout's AGENTS.md starting `**Discardable**:` whose backtick spans
name them, e.g. **Discardable**: `out/`, `*.egg-info`. Each is one path
component, with at most a leading or trailing `*`; an ignored entry with a
component matching one is removed with the worktree unasked, counted as
declared-discardable file(s) apart from caches. The list holds only what git
ignores, so a modified or untracked file never counts, nothing at or beneath
`.git` or `.scratch` is ever matched, and a bare `*` is never honoured. A
registered worktree found beneath a declared path is removed as one, and its
uncommitted work refuses. Anything outside the list still refuses.

--keep-e2e-artifacts (single-branch form only) keeps a worktree's ignored
e2e evidence instead of refusing over it or discarding it (#2141): each ignored
file under e2e-artifacts/ moves into the primary checkout at
e2e-artifacts/<worktree directory>-worktree/<its path below e2e-artifacts/>,
after every guard has passed, and the removal goes on. Any other ignored file,
and every modified or untracked one, refuses as before (--discard still
discards them; the evidence is kept first). It refuses, moving nothing, when a
destination file already exists. A failure while moving says how many files
had moved already. A nested worktree's files are never kept. --dry-run says
"would keep" and moves nothing; the blockers it lists leave out what would be
kept.

--unlock-agent <id> (single-branch form only) lifts a subagent's lock. Claude
Code locks each isolation worktree with the reason
`claude agent agent-<id> (pid ...)` and keeps the lock after the subagent
returns. With the flag, a worktree whose lock reason names <id> is unlocked
once every other guard has passed, and the cleanup goes on; an unlocked
worktree is cleaned up as usual. Any other lock, naming another agent or
none, refuses and stays, --discard or not. Without the flag nothing is
unlocked, and a locked worktree is refused.

A branch the merged check refuses is deleted unasked, by the single-branch
form and by --reap, when its ticket implement-<n> is closed and neither the
local branch nor its fetched origin copy holds a commit past its base (#1545):
origin/<default>, or the recorded spec base. A closed ticket whose branch holds
a commit ahead keeps the refusal and --force. The worktree guards above still
apply. --sweep, which lists merged branches only, does not take this path.

A linked worktree registered with any repo and nested beneath the one being
removed — a timing or verification checkout under .scratch/ — is removed
first, each against its own repo, so none is left registered; a locked one
refuses until --discard. A directory that merely copies a worktree is not
registered, so it is plain files. What git does
not hold in it (modified, untracked or ignored files) refuses as ignored files
under its path and takes --discard like any other; a clean one is not a
blocker.

An ignored directory is judged by what it holds, never by its entry: git
collapses one to a single line whether it is empty or holds hundreds. A
directory with no file anywhere beneath it loses nothing, so it never
refuses — it goes with the worktree, and the run prints one line naming it.
One holding files refuses with their true count and their real names, so
--discard is never approved against a number that understates the loss. A
directory the walk cannot read is not known to be empty, so it still
refuses.

Merged means landed on the default branch, by a merged PR whose head is the
tip or has the tip as an ancestor (#2140: `gh pr update-branch` moves the
remote head past the local tip; the fork-point and own-commit rules below
apply to it) or, without gh, the tip being an ancestor of origin/<default>.
A slice of a spec — a branch whose recorded base, `git config branch.<branch>.base`, is
spec-<p> — also counts as merged once it has landed on spec-<p> the same way.
A PR into any other base is not a landing: a branch with no recorded base
merged only into some spec-* branch is refused.

The ancestor test never counts a branch still at its fork point (#1464): a
fresh workspace is an ancestor of any base that moved past it, and has landed
nothing. The fork point is `git config branch.<branch>.forkpoint`, recorded by
implement-dispatch, else the oldest entry of the branch's reflog. With neither,
the branch is not merged.

Nor does it count a branch with no commit of its own (#1470): a worker that
syncs onto a moved base before its first commit fast-forwards off the fork
point. The branch's reflog must hold a `commit` entry; a fast-forward or
rebase sync writes none, and an unreadable reflog is not merged. Work that
reached the branch only by cherry-pick, revert or a merge commit writes other
entries, so such a branch is refused too: clean it up by hand.

The claim clears with the merge: every ticket the branch's merged PR closes
in this repo, plus the branch's own implement-<n> (or a spec's integration
branch spec-<p>, for the spec issue <p>), loses its in-progress label and its
assignees once that issue is closed. A clump lands as one PR
closing several tickets, and its closingIssuesReferences is that list. A
slice landed on spec-<p> clears its own ticket's claim while the ticket is
still open, and leaves it open: the spec's integration PR closes it.

Every local branch delete first records the tip under
refs/deleted/<branch>@<short sha>, which
`git branch <branch> refs/deleted/<branch>@<short sha>` restores.

A linked worktree is never removed while a live session is in it: a sessions
registry session refuses unless its sessionId equals a herdr agent's
agent_session.value for that worktree, in which case the herdr agent's own
status decides it instead — working or blocked (or herdr cannot classify it)
refuses, idle (or done) this run closes its pane and the removal proceeds. A
registry session with no matching herdr agent always refuses. Both guards
read again immediately before the removal: a file or a live session that
appeared after they passed refuses, and --discard never covers it. Other idle
entries under .claude/worktrees are listed as "stale, not removed", bar a
directory that is not a worktree but holds one. The
herdr workspaces of removed worktrees close at exit, after everything else.
"#;

fn die(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("merge-cleanup: {}", msg.as_ref());
    ExitCode::FAILURE
}

/// The skills repo's locked toolsets: lockfile, the tree its install fills,
/// and the command that installs it.
const LOCKED_TOOLS: [(&str, &str, &str, &[&str]); 2] =
    [("uv.lock", ".venv", "uv", &["sync", "--locked"]), ("package-lock.json", "node_modules", "npm", &["ci"])];

/// `--quiet`: set once in `main`, read by `skip`, which the free functions
/// call as well as `Cleanup`.
static QUIET: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

fn quiet() -> bool {
    QUIET.load(std::sync::atomic::Ordering::Relaxed)
}

fn skip(what: &str, why: &str) {
    if !quiet() {
        safe_println!("skipped {what} ({why})");
    }
}

#[derive(Default)]
struct Args {
    repo: String,
    branch: String,
    pr: String,
    sweep: bool,
    reap: bool,
    root: String,
    dry: bool,
    force: bool,
    discard: bool,
    keep_e2e: bool,
    unlock_agent: Option<String>,
    yes: bool,
    quiet: bool,
}

enum Parsed {
    Help,
    Args(Args),
    Err(String),
}

/// A flag's value; a flag with nothing after it reads as empty.
fn value(it: &mut impl Iterator<Item = String>) -> String {
    it.next().unwrap_or_default()
}

fn parse_args(argv: impl IntoIterator<Item = String>) -> Parsed {
    let mut a = Args::default();
    let mut it = argv.into_iter();
    while let Some(arg) = it.next() {
        match arg.as_str() {
            "--repo" => a.repo = value(&mut it),
            "--pr" => a.pr = value(&mut it),
            "--sweep" => a.sweep = true,
            "--reap" => a.reap = true,
            "--root" => a.root = value(&mut it),
            "--force" => a.force = true,
            "--discard" => a.discard = true,
            "--keep-e2e-artifacts" => a.keep_e2e = true,
            "--unlock-agent" => {
                // A following flag is not an id, and a missing one must not
                // read as the flag left off.
                let id = value(&mut it);
                if id.is_empty() || id.starts_with('-') {
                    return Parsed::Err("--unlock-agent needs an agent id".into());
                }
                a.unlock_agent = Some(id);
            }
            "--yes" => a.yes = true,
            "--dry-run" => a.dry = true,
            "--quiet" => a.quiet = true,
            "-h" | "--help" => return Parsed::Help,
            f if f.starts_with('-') => return Parsed::Err(format!("unknown flag: {f}")),
            _ => {
                if !a.branch.is_empty() || !a.pr.is_empty() {
                    return Parsed::Err("one branch at a time".into());
                }
                // A bare number or a PR URL is a PR; anything else is a branch.
                if arg.starts_with(|c: char| c.is_ascii_digit()) {
                    if arg.chars().all(|c| c.is_ascii_digit()) {
                        a.pr = arg;
                    } else {
                        a.branch = arg;
                    }
                } else if let Some(tail) = pr_url_tail(&arg) {
                    a.pr = tail.chars().take_while(char::is_ascii_digit).collect();
                } else {
                    a.branch = arg;
                }
            }
        }
    }
    Parsed::Args(a)
}

/// The text after the last `/pull/` of a URL.
fn pr_url_tail(arg: &str) -> Option<&str> {
    let scheme = arg.find("://")?;
    let after = &arg[scheme + 3..];
    let i = after.rfind("/pull/")?;
    Some(&after[i + "/pull/".len()..])
}

fn head_of(path: &str) -> Option<String> {
    quiet_stdout("git", &["-C", path, "rev-parse", "--abbrev-ref", "HEAD"])
}

/// What proved a branch merged: the sha it is landed up to, the proof, and
/// the merged PR's number when a PR is what proved it. The number matters
/// past the display string: a branch name can carry several merged PRs over
/// its life, and only the one whose head is this tip says which tickets
/// this landing closed.
struct Merged {
    at: String,
    by: String,
    pr: Option<String>,
    /// A slice that landed on its spec's integration branch rather than the
    /// default branch.
    slice: bool,
}

struct Cleanup {
    dry: bool,
    force: bool,
    discard: bool,
    /// `--unlock-agent`: the subagent whose worktree lock this run may lift.
    unlock_agent: Option<String>,
    keep_e2e: bool,
    home: String,
    /// Worktrees this run passed the guard for, dry runs included.
    removal_targets: Vec<String>,
    /// Worktrees this run removed; their herdr workspaces close at exit.
    removed_worktrees: Vec<String>,
    /// Set by `clear_ticket_if_closed` when its `gh issue edit` fails,
    /// after the git cleanup it ran alongside already succeeded. Kept
    /// separate from `cleanup_branch`'s own bool, which callers read as
    /// "the branch and worktree are gone" — folding this into it made a
    /// fully cleaned branch look like a survivor, both in the sweep table
    /// and in the single-branch `report_stale` gate. `cleanup_branch` resets
    /// this itself at the start of every call, so a caller doing more than
    /// one branch reads it right after each call with no reset of its own.
    claim_clear_failed: bool,
    /// Same shape as `claim_clear_failed`, for a denied or failed `git push
    /// origin --delete`. The local branch and worktree are still gone by
    /// the time this can be true, so it does not make `cleanup_branch`
    /// return false either — it only fails the exit code and, via
    /// `clear_ticket_if_closed`'s wording, stops that function from calling
    /// git cleanup complete when it wasn't.
    remote_delete_failed: bool,
}

/// The herdr agents whose cwd is in `wt`; `Err` when `herdr agent list`
/// fails or answers something unreadable.
fn herdr_agents_in(wt: &str) -> Result<Vec<Agent>, ()> {
    let out = quiet_stdout("herdr", &["agent", "list"]).ok_or(())?;
    let agents = herdr::parse_agents(&out).ok_or(())?;
    Ok(agents.into_iter().filter(|a| in_tree(a.cwd(), wt)).collect())
}

enum HerdrAnswer {
    /// herdr is not on PATH.
    Absent,
    /// `herdr agent list` failed or answered something unreadable.
    Failed,
    /// The herdr agents whose cwd is in the worktree.
    Agents(Vec<Agent>),
}

struct Occupancy {
    /// Registry sessions no herdr agent explains, as "pid <n>".
    unresolved: Vec<String>,
    herdr: HerdrAnswer,
}

impl Occupancy {
    /// What a removal would be refused over, named the way `guard_live`
    /// names it: the unresolved registry sessions if there are any, else the
    /// herdr agents that are not idle — or herdr itself when it could not
    /// answer. Empty means the guard would clear the worktree.
    fn live_items(&self) -> Vec<String> {
        if !self.unresolved.is_empty() {
            return self.unresolved.clone();
        }
        match &self.herdr {
            HerdrAnswer::Absent => Vec::new(),
            HerdrAnswer::Failed => vec!["herdr agent list failed".into()],
            HerdrAnswer::Agents(agents) => blockers(agents),
        }
    }

    /// Nothing the guard would refuse on: no unresolved session, and herdr
    /// absent or answering with idle agents only.
    fn is_clear(&self) -> bool {
        self.live_items().is_empty()
    }
}

/// The agents that block a removal, as "herdr agent <name> (<pane>)": every
/// one that is not idle, and every one herdr gives no name — an agent that
/// cannot be named cannot be classified, so it never clears the worktree,
/// and a registry session it explains is refused through it instead.
fn blockers(agents: &[Agent]) -> Vec<String> {
    agents
        .iter()
        .filter(|a| !a.is_idle() || a.name().is_empty())
        .map(|a| match a.name() {
            "" => format!("an unnamed herdr agent ({})", a.pane()),
            name => format!("herdr agent {name} ({})", a.pane()),
        })
        .collect()
}

/// `HELP` with its cache-name list filled from `CACHE_DIRS`, so the help
/// cannot name a set of caches the guard does not use.
fn help_text() -> String {
    let (last, rest) = CACHE_DIRS.split_last().expect("CACHE_DIRS is not empty");
    HELP.replace("{cache_names}", &format!("{} or {last}", rest.join(", ")))
}

fn refuse_live(wt: &str, items: &[String], suffix: &str) {
    eprintln!("merge-cleanup: refusing to remove {wt} — a live session is in it: {}{suffix}", items.join(", "));
}

impl Cleanup {
    /// On a dry run, say what would run; otherwise announce it and run it
    /// with its output passed through.
    fn step(&self, what: &str, program: &str, args: &[&str]) -> bool {
        if self.dry {
            safe_println!("would {what}: {program} {}", args.join(" "));
            return true;
        }
        safe_println!("{what}");
        run_status(program, args)
    }

    /// `step` for bookkeeping nobody acts on — pruning, the fast-forward:
    /// under `--quiet` it runs without a word.
    fn chatter_step(&self, what: &str, program: &str, args: &[&str]) -> bool {
        if quiet() && !self.dry {
            return run_status(program, args);
        }
        self.step(what, program, args)
    }

    /// `--dry-run`'s blocker lines: everything that would stop `b`'s
    /// workspace being removed, by category, through the same reads the
    /// guards make. Printed ahead of the merged check, so a worker can name
    /// them at PR-up while the branch is unmerged; `blockers: none` when
    /// there are none, so a run that printed nothing is never read as a
    /// clean one.
    fn report_blockers(&self, repo: &str, listing: Result<&Worktrees, &String>, b: &str) {
        let mut lines = Vec::new();
        // A listing git could not produce is a blocker, not "no workspace".
        let held = match listing {
            Ok(w) => w.linked_holding(b).map(|wt| (wt, w.primary())),
            Err(e) => {
                lines.push(format!("unreadable {e}"));
                None
            }
        };
        let unheld = if held.is_none() { format!(" (no linked worktree holds {b})") } else { String::new() };
        if let Some((wt, primary)) = held {
            match WorktreeFiles::read(wt, primary) {
                None => lines.push("unreadable git status failed".to_string()),
                Some(mut files) => {
                    // A landed branch's scratch is discarded, not a blocker.
                    let landed = self.is_merged(repo, b).is_some();
                    files.drop_scratch();
                    if self.keep_e2e && files.nested.is_empty() {
                        files.ignored.retain(|f| e2e_rest(f).is_none());
                    }
                    let (ignored, scratch) = (files.ignored.clone(), if landed { Vec::new() } else { files.scratch.clone() });
                    // Names are shown as the refusal shows them
                    // (`names_shown`). A scratch
                    // tree can hold thousands of files: the count stays the
                    // file count, the names collapse nested worktrees.
                    let scratch_count = scratch.len();
                    let scratch = collapse_nested_worktrees(wt, &scratch);
                    for (kind, names, count) in [
                        (DirtyKind::Modified, files.modified.clone(), files.modified.len()),
                        (DirtyKind::Untracked, files.untracked.clone(), files.untracked.len()),
                        (DirtyKind::Ignored, ignored.clone(), ignored.len()),
                        (DirtyKind::Scratch, scratch, scratch_count),
                    ] {
                        if !names.is_empty() {
                            lines.push(format!("{} {count} file(s): {}", kind.label(), names_shown(kind, &names)));
                        }
                    }
                }
            }
            let live = self.occupancy(wt).live_items();
            if !live.is_empty() {
                lines.push(format!("live-session {}", live.join(", ")));
            }
        }
        if lines.is_empty() {
            safe_println!("blockers: none{unheld}");
        }
        for l in lines {
            safe_println!("blocker: {l}");
        }
    }

    /// What is alive in `wt`, classified once for both the guard and the
    /// stale report, so a worktree is listed as stale exactly when the guard
    /// would clear it. Two sources: a sessions registry file whose cwd is
    /// in the workspace and whose pid is alive is unresolved — unless its
    /// sessionId equals a herdr agent's agent_session.value for that same
    /// worktree, in which case that session is the worker's own pane and the
    /// herdr agent's status decides it instead.
    fn occupancy(&self, wt: &str) -> Occupancy {
        self.occupancy_excusing(wt, &[])
    }

    /// `occupancy`, with the registry sessions in `excused` explained away
    /// too: the ones `guard_live` already cleared by closing their idle
    /// herdr pane, which herdr stops listing once the pane is gone while the
    /// session's pid may take a moment longer to exit.
    fn occupancy_excusing(&self, wt: &str, excused: &[String]) -> Occupancy {
        let herdr = match on_path("herdr").then(|| herdr_agents_in(wt)) {
            None => HerdrAnswer::Absent,
            Some(Err(())) => HerdrAnswer::Failed,
            Some(Ok(agents)) => HerdrAnswer::Agents(agents),
        };
        // A registry session is explained away only by a herdr agent whose
        // own sessionId matches it — herdr agent list has to have answered.
        let herdr_sessions: Vec<&str> = match &herdr {
            HerdrAnswer::Agents(agents) => agents.iter().map(Agent::session).filter(|s| !s.is_empty()).collect(),
            _ => Vec::new(),
        };
        let unresolved = sessions::live_in(Path::new(&self.home), wt)
            .into_iter()
            .filter(|s| s.session_id.is_empty() || !(herdr_sessions.contains(&s.session_id.as_str()) || excused.contains(&s.session_id)))
            .map(|s| format!("pid {}", s.pid))
            .collect();
        Occupancy { unresolved, herdr }
    }

    /// The lock guard, for `--unlock-agent`: `Some(true)` when `wt` is
    /// locked by that agent, so the lock may be lifted once every other guard
    /// has passed; any other lock refuses. Without the flag git's own refusal
    /// of a locked worktree stands.
    fn guard_lock(&self, wt: &str, listing: &Worktrees) -> Option<bool> {
        let Some(id) = &self.unlock_agent else {
            return Some(false);
        };
        let Some(reason) = listing.linked().iter().find(|w| w.path == wt).and_then(|w| w.lock.as_deref()) else {
            return Some(false);
        };
        // Claude Code's reason: `claude agent agent-<id> (pid ...)`.
        let holder = reason.strip_prefix("claude agent agent-").and_then(|r| r.split_whitespace().next());
        if holder == Some(id.as_str()) {
            return Some(true);
        }
        eprintln!("merge-cleanup: refusing to remove {wt} — it is locked and the lock does not name agent {id} (lock reason: {reason:?}); left locked");
        None
    }

    /// The live-session guard. An unresolved registry session refuses. A
    /// herdr agent whose cwd is in the workspace refuses only while its
    /// agent_status is working or blocked (or herdr cannot classify it); an
    /// idle one (idle or done) has its pane closed by this run, then proceeds.
    /// `None` refuses; otherwise the (pane, sessionId) of each agent whose
    /// pane it closed, for `recheck` to excuse.
    fn guard_live(&self, wt: &str) -> Option<Vec<(String, String)>> {
        let occupancy = self.occupancy(wt);
        if !occupancy.unresolved.is_empty() {
            refuse_live(wt, &occupancy.unresolved, "");
            return None;
        }
        let agents = match occupancy.herdr {
            HerdrAnswer::Absent => {
                skip("the herdr agent check", "herdr is not on PATH");
                return Some(Vec::new());
            }
            // A herdr that cannot answer cannot clear the workspace either.
            HerdrAnswer::Failed => {
                eprintln!("merge-cleanup: refusing to remove {wt} — herdr agent list failed");
                return None;
            }
            HerdrAnswer::Agents(agents) => agents,
        };
        // Classify every agent before closing any: a working or blocked
        // sibling must refuse the whole worktree before an idle one is
        // touched, so the outcome never depends on herdr agent list's order.
        let blockers = blockers(&agents);
        if !blockers.is_empty() {
            refuse_live(wt, &blockers, "");
            return None;
        }
        for a in &agents {
            let (name, pane) = (a.name(), a.pane());
            if !self.step(&format!("closing idle herdr agent {name}'s pane ({pane})"), "herdr", &["pane", "close", pane]) {
                eprintln!("merge-cleanup: refusing to remove {wt} — failed to close herdr agent {name}'s pane ({pane})");
                return None;
            }
        }
        Some(agents.iter().map(|a| (a.pane().to_string(), a.session().to_string())).collect())
    }

    /// The guards' read, taken again with no step between it and the forced
    /// removal, since `--force` also turns off git's own last
    /// dirty-worktree check. Anything that appeared after the guards passed
    /// refuses the way the guards do, named — a modified, untracked or
    /// non-cache ignored file (`--discard` covered only what `guard_files`
    /// reported), or a live session. An ignored directory whose walk now
    /// fails reads as a new ignored entry, so it refuses here as it does
    /// there. The window between this read and git's removal is not zero;
    /// only dropping `--force` would close it, and that was ruled out.
    fn recheck(&self, wt: &str, primary: &str, approved: &mut WorktreeFiles, closed: &[(String, String)], landed: bool) -> bool {
        const LATE: &str = " (appeared after the guards passed)";
        let Some(mut now) = WorktreeFiles::read(wt, primary) else {
            eprintln!("merge-cleanup: refusing to remove {wt} — git status failed there{LATE}");
            return false;
        };
        if landed {
            // A file that appeared since the guards is discarded too, and
            // named with the rest.
            now.drop_scratch();
            let new: Vec<String> = now.scratch.iter().filter(|f| !approved.scratch.contains(f)).cloned().collect();
            approved.scratch.extend(new);
        }
        let late = now.since(approved);
        if late.is_dirty() {
            eprintln!("merge-cleanup: refusing to remove {wt} — {}{LATE}", late.dirty_text());
            return false;
        }
        let excused: Vec<String> = closed.iter().map(|(_, s)| s.clone()).filter(|s| !s.is_empty()).collect();
        let occupancy = self.occupancy_excusing(wt, &excused);
        let mut live = occupancy.live_items();
        // Any agent whose pane `guard_live` did not close refuses, idle
        // included: idle is what clears a pane the guard closes, not one
        // that arrived after it.
        if let HerdrAnswer::Agents(agents) = &occupancy.herdr {
            let late = agents.iter().filter(|a| a.is_idle() && !a.name().is_empty() && !closed.iter().any(|(p, _)| p == a.pane()));
            live.extend(late.map(|a| format!("herdr agent {} ({})", a.name(), a.pane())));
        }
        if !live.is_empty() {
            refuse_live(wt, &live, LATE);
            return false;
        }
        true
    }

    /// The uncommitted-files guard. `git worktree remove --force` discards
    /// everything git does not hold, so modified, untracked or ignored
    /// files refuse the removal unless --discard — `.scratch/` included,
    /// except on a `landed` branch, whose scratch is moved aside into
    /// `scratch` (#1699) and goes without asking.
    /// Caches (`is_cache`) never refuse; their count and first names are
    /// printed as "cache file(s)", since they go too — a label distinct
    /// from the non-cache "ignored file(s)" refusal above, so a name
    /// approved for loss in one line is never misread as belonging to the
    /// other's.
    ///
    /// An ignored directory holding no file anywhere beneath it is not among
    /// them. An earlier ruling went the other way, and its reasoning was
    /// deny-by-default carried to its end: git reports an ignored directory
    /// as one entry whether or not it has contents, a process can fill it
    /// between this read and the removal, an empty directory can itself be
    /// intentional, and a caller who really means it has --discard. What
    /// beat that was not a preference but a cost nobody had counted: agents
    /// are denied --discard, so every such refusal spends one of Chris's
    /// hands, and `e2e-artifacts/` — recreated by every `npm test` run —
    /// spent six in a row. A guard that cries wolf on the case with nothing
    /// to lose is not stricter, it is noisier, and the noise is paid for in
    /// the attention the real refusals need. So the posture is narrowed,
    /// not abandoned: only a directory proved file-free by a walk is
    /// exempt, an unreadable one still refuses, and everything the earlier
    /// ruling worried about for a directory with contents still holds.
    ///
    /// `None` refuses. Otherwise what it read, which is what it approved:
    /// `recheck` compares against it, and its empty ignored directories are
    /// for the caller to name once the removal has actually happened, as it
    /// does the scratch: the ruling
    /// asks that the output stay a full account of what cleanup touched, and
    /// this guard runs before `guard_live`, so a line printed here would
    /// announce a removal that a live session then goes on to refuse.
    fn guard_files(&self, wt: &str, primary: &str, landed: bool) -> Option<WorktreeFiles> {
        let Some(mut files) = WorktreeFiles::read(wt, primary) else {
            eprintln!("merge-cleanup: refusing to remove {wt} — git status failed there");
            return None;
        };
        // Judged apart: a landed branch's scratch goes unasked, and is named
        // by the caller once the removal has happened.
        if landed {
            files.drop_scratch();
        }
        if self.keep_e2e && !self.plan_keep(wt, primary, &mut files) {
            return None;
        }
        if files.is_dirty() {
            if !self.discard {
                eprintln!("merge-cleanup: refusing to remove {wt} — {} (--discard overrides){}", files.dirty_text(), files.declare_hint());
                return None;
            }
            safe_println!("--discard: {wt} — {}", files.dirty_text());
        }
        let would = if self.dry { "would discard" } else { "discarding" };
        for (kind, names) in [("cache", &files.caches), ("declared-discardable", &files.declared)] {
            if !names.is_empty() {
                safe_println!("{would} {} {kind} file(s) in {wt}: {}", names.len(), first_names(names));
            }
        }
        Some(files)
    }

    /// `--keep-e2e-artifacts` (#2141), the read half: every ignored file
    /// under `e2e-artifacts/` leaves `ignored` for `kept`, approved to be moved
    /// by `keep_files` once the guards have all passed, so nothing moves for a
    /// removal that is then refused. Everything else ignored stays in `ignored`
    /// and refuses as before. A nested worktree's files are never kept. False
    /// refuses: a destination that already exists, or cannot be read, would be
    /// written over.
    fn plan_keep(&self, wt: &str, primary: &str, files: &mut WorktreeFiles) -> bool {
        if !files.nested.is_empty() {
            return true;
        }
        let (kept, rest): (Vec<String>, Vec<String>) = std::mem::take(&mut files.ignored).into_iter().partition(|f| e2e_rest(f).is_some());
        files.ignored = rest;
        let dest = keep_dest(wt, primary);
        for f in &kept {
            let to = dest.join(e2e_rest(f).unwrap_or_default());
            let why = match to.symlink_metadata() {
                Ok(_) => "already exists",
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
                Err(_) => "could not be read",
            };
            eprintln!("merge-cleanup: refusing to remove {wt} — --keep-e2e-artifacts: {} {why}; nothing was moved", to.display());
            return false;
        }
        files.kept = kept;
        true
    }

    /// `--keep-e2e-artifacts`, the move half, run after every guard: each
    /// file in `kept` goes to `<primary>/e2e-artifacts/<worktree dir>-worktree/`
    /// at its path below `e2e-artifacts/`. Not all-or-nothing: a failure
    /// partway says how many files had already moved and where, and refuses
    /// the removal. A dry run names the move and makes it not.
    fn keep_files(&self, wt: &str, primary: &str, kept: &[String]) -> bool {
        let dest = keep_dest(wt, primary);
        if self.dry {
            safe_println!("would keep {} ignored file(s) from {wt} in {}: {}", kept.len(), dest.display(), first_names(kept));
            return true;
        }
        for (done, f) in kept.iter().enumerate() {
            let (from, to) = (Path::new(wt).join(f), dest.join(e2e_rest(f).unwrap_or_default()));
            let moved = to.parent().map_or(Ok(()), std::fs::create_dir_all).and_then(|()| move_file(&from, &to));
            if let Err(e) = moved {
                eprintln!(
                    "merge-cleanup: refusing to remove {wt} — --keep-e2e-artifacts: could not move {} to {}: {e}; {done} of {} file(s) were already moved into {}",
                    from.display(),
                    to.display(),
                    kept.len(),
                    dest.display()
                );
                return false;
            }
        }
        safe_println!("kept {} ignored file(s) from {wt} in {}: {}", kept.len(), dest.display(), first_names(kept));
        true
    }

    /// Other workspaces under <repo>/.claude/worktrees the guard would clear,
    /// no commits ahead of the default branch and nothing on disk git does
    /// not hold (ignored files and caches included — .scratch evidence is
    /// work too; an ignored directory with no file beneath it is not, so a
    /// sibling holding only one is listed here):
    /// listed for the owner, never removed. A folder there that git no
    /// longer tracks as a worktree is listed too, marked. This run's removal
    /// targets are not "other".
    fn stale_worktrees(&self, repo: &str, primary: &str) -> Vec<String> {
        let default = default_branch(Path::new(repo));
        let mut base = format!("origin/{default}");
        if !quiet_ok("git", &["-C", primary, "show-ref", "-q", "--verify", &format!("refs/remotes/{base}")]) {
            base = default;
        }
        let mut stale = Vec::new();
        for e in subdirs(&format!("{primary}/.claude/worktrees")) {
            if self.removal_targets.contains(&e) {
                continue;
            }
            let mark = if !is_worktree_root(&e) {
                // A directory holding nothing but worktrees is their
                // parent, not a leftover.
                if holds_only_worktrees(&e) {
                    continue;
                }
                " (not a git worktree)"
            } else {
                if quiet_stdout("git", &["-C", &e, "rev-list", "--count", &format!("{base}..HEAD")]).as_deref() != Some("0") {
                    continue;
                }
                if !WorktreeFiles::read(&e, primary).is_some_and(|f| !f.is_dirty() && f.caches.is_empty()) {
                    continue;
                }
                ""
            };
            if self.occupancy(&e).is_clear() {
                stale.push(format!("{e}{mark}"));
            }
        }
        stale
    }

    /// `repos` pairs each repo with its primary checkout, as the caller's
    /// listing named it; a repo git could not list is the caller's to skip.
    fn report_stale(&self, repos: &[(String, String)]) {
        if quiet() {
            return;
        }
        let list: Vec<String> = repos.iter().flat_map(|(r, primary)| self.stale_worktrees(r, primary)).collect();
        if list.is_empty() {
            return;
        }
        safe_println!();
        safe_println!("stale, not removed:");
        for e in list {
            safe_println!("  {e}");
        }
    }

    /// herdr keeps its own workspace record per checkout. Once the checkout
    /// is gone, close the herdr workspace whose path matched, so herdr does
    /// not keep panes open on deleted directories. It closes every pane
    /// there, the one this runs in included, so this runs once, after
    /// everything else.
    fn close_removed_herdr_workspaces(&self) {
        for wt in &self.removed_worktrees {
            if !on_path("herdr") {
                skip("the herdr workspace close", "herdr is not on PATH");
                continue;
            }
            let ids = herdr::workspaces_at(&quiet_stdout("herdr", &["workspace", "list"]).unwrap_or_default(), wt);
            if ids.is_empty() {
                skip("the herdr workspace close", &format!("no herdr workspace at {wt}"));
                continue;
            }
            for id in ids {
                self.step(&format!("closing herdr workspace {id}"), "herdr", &["workspace", "close", &id]);
            }
        }
    }

    /// Step 6: pull, then bring what the skills repo installs from its own
    /// tree up to the tip. Each of those reads its own record, so one having
    /// nothing to do never skips the next.
    fn fast_forward_and_rebuild(&self, primary: &str, default: &str) {
        self.chatter_step(&format!("fast-forwarding {default} in {primary}"), "git", &["-C", primary, "pull", "--ff-only", "--quiet"]);
        // A dry run never pulls, so HEAD does not move; nothing past here can
        // fire without a real pull having happened first.
        if self.dry || !Path::new(&format!("{primary}/flow/lane-install.sh")).is_file() {
            return;
        }
        self.rebuild_lane(primary);
        self.install_locked_tools(primary);
    }

    /// Install each of `LOCKED_TOOLS` whose lockfile differs from the copy
    /// its last successful install left in its tree. Never judged by what
    /// this run's pull moved: a lockfile can arrive by a plain pull or a
    /// direct push. One lock covers the compare and the install, so a second
    /// run waits and then reads the first one's record.
    fn install_locked_tools(&self, primary: &str) {
        let state = format!("{}/.local/state/lane", self.home);
        let lock = std::fs::create_dir_all(&state).and_then(|()| {
            let f = std::fs::OpenOptions::new().create(true).truncate(false).write(true).open(format!("{state}/tools-install.lock"))?;
            // Said even under --quiet: the holder can be an install minutes
            // long, and silence reads as a hang.
            if let Err(e) = f.try_lock() {
                if matches!(e, std::fs::TryLockError::WouldBlock) {
                    safe_println!("waiting for another run's install to finish");
                }
                f.lock()?;
            }
            Ok(f)
        });
        let _held = match lock {
            Ok(f) => f,
            Err(e) => {
                eprintln!("merge-cleanup: installing no locked tools, could not lock {state}/tools-install.lock: {e}");
                return;
            }
        };
        for (lockfile, tree, program, args) in LOCKED_TOOLS {
            let wanted = match std::fs::read(format!("{primary}/{lockfile}")) {
                Ok(bytes) => bytes,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
                Err(e) => {
                    eprintln!("merge-cleanup: could not read {primary}/{lockfile}: {e}");
                    continue;
                }
            };
            let record = format!("{primary}/{tree}/.installed-{lockfile}");
            let why = match std::fs::read(&record) {
                Ok(installed) if installed == wanted => continue,
                Ok(_) => format!("{lockfile} changed since the last install"),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => format!("{tree} records no install of {lockfile}"),
                Err(e) => format!("could not read {record}: {e}"),
            };
            // Dropped before the install: one that fails partway leaves a
            // tree the old record no longer describes.
            if let Err(e) = std::fs::remove_file(&record)
                && e.kind() != std::io::ErrorKind::NotFound
            {
                eprintln!("merge-cleanup: not installing {lockfile}, could not drop {record}: {e}");
                continue;
            }
            let command = format!("{program} {}", args.join(" "));
            safe_println!("{why}: running {command} in {primary}");
            let bound = env_ms_or("LANE_INSTALL_TIMEOUT_MS", 600_000);
            let failure = match lane::runner::run_in_timeout(Some(Path::new(primary)), program, args, bound) {
                Ok(out) if out.success => {
                    if let Err(e) = std::fs::write(&record, &wanted) {
                        eprintln!("merge-cleanup: {command} succeeded but {record} could not be written, so the next run installs again: {e}");
                    }
                    continue;
                }
                Ok(out) => out.combined,
                Err(e) => e.to_string(),
            };
            eprintln!("merge-cleanup: {command} failed, the next run retries:");
            eprintln!("{failure}");
        }
    }

    /// Rebuild the lane binaries when flow/lane moved past the build.
    /// Compare against a recorded build sha, not this run's own pre-pull
    /// HEAD — a pull elsewhere can already have landed the tip before this
    /// run starts. `flow/lane-install.sh` records the sha it installed from
    /// on every successful install, run by hand or from here, so a missing
    /// record is untrusted rather than a fallback to this run's own HEAD:
    /// it rebuilds once regardless of whether this run's pull moved
    /// anything, the same failure shape the old old_head/new_head check
    /// missed.
    fn rebuild_lane(&self, primary: &str) {
        let new_head = quiet_stdout("git", &["-C", primary, "rev-parse", "HEAD"]).unwrap_or_default();
        if new_head.is_empty() {
            return;
        }
        let install = format!("{primary}/flow/lane-install.sh");
        let build_sha_file = format!("{}/.local/state/lane/build-sha", self.home);
        let recorded = std::fs::read_to_string(&build_sha_file).ok().map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
        if let Some(baseline) = &recorded {
            if quiet_ok("git", &["-C", primary, "diff", "--quiet", baseline, &new_head, "--", "flow/lane"]) {
                return;
            }
        }
        let why = if recorded.is_some() { "flow/lane changed" } else { "no recorded build sha" };
        safe_println!("{why}: rebuilding the lane binaries");
        let failure = match lane::runner::run("bash", &[&install]) {
            Ok(out) if out.success => return,
            Ok(out) => out.combined,
            Err(e) => e.to_string(),
        };
        eprintln!("merge-cleanup: lane rebuild failed, keeping the installed binaries:");
        eprintln!("{failure}");
    }

    fn sweep(&mut self, root: &str, yes: bool) -> ExitCode {
        let root_dir = root.trim_end_matches('/');
        let mut repos = Vec::new();
        let mut plan = Vec::new();
        // The plan: every merged branch, with its distance past its merge
        // proof, before anything is touched.
        for d in subdirs(root_dir) {
            let d = format!("{root}/{}/", d.rsplit('/').next().unwrap_or(""));
            if !quiet_ok("git", &["-C", &d, "rev-parse", "--git-dir"]) {
                continue;
            }
            let listing = worktree::list(&d);
            match &listing {
                Ok(w) => repos.push((d.clone(), w.primary().to_string())),
                Err(e) => skip("the stale-worktree report", e),
            }
            let default = default_branch(Path::new(&d));
            let heads = quiet_stdout("git", &["-C", &d, "for-each-ref", "--format=%(refname:short)", "refs/heads/"]).unwrap_or_default();
            for b in heads.lines().filter(|b| !b.is_empty() && *b != default) {
                if let Some(m) = self.is_merged(&d, b) {
                    let n = quiet_stdout("git", &["-C", &d, "rev-list", "--count", &format!("{}..{b}", m.at)]).unwrap_or_else(|| "?".into());
                    let (files, held) = worktree_plan(listing.as_ref().ok(), b);
                    plan.push(PlanRow { repo: d.clone(), branch: b.to_string(), unlanded: unlanded_text(&n, &m.by), files, held });
                }
            }
        }
        if !plan.is_empty() {
            let header = if self.dry { "sweep plan (dry run)" } else { "sweep plan" };
            safe_println!("{header}: {} merged branch(es) under {root}", plan.len());
            for row in &plan {
                let files = match (&row.files, row.held) {
                    (None, _) => String::new(),
                    (Some(files), None) => format!("  worktree: {files}"),
                    (Some(files), Some(held)) => format!("  worktree: {files} ({held})"),
                };
                safe_println!("  {} {}  {}{files}", row.name(), row.branch, row.unlanded);
            }
            // Nothing is deleted until confirmed. A closed or non-terminal
            // stdin is not a yes: an unattended sweep needs --yes on the line,
            // and it is told so rather than asked a question nobody can
            // answer. The question goes to stderr, so a sweep piped into
            // `tee` or `less` still shows it.
            if !self.dry && !yes {
                if !std::io::stdin().is_terminal() {
                    return die("stdin is not a terminal; pass --yes");
                }
                eprint!("delete these branches and their worktrees? [y/N] ");
                let mut ans = String::new();
                let _ = std::io::stdin().read_line(&mut ans);
                // A deliberate no is an answer, not a failure: the operator
                // who reads the plan and declines still gets the stale
                // report, and a wrapper sees success.
                if !matches!(ans.trim(), "y" | "Y" | "yes" | "YES") {
                    eprintln!("merge-cleanup: nothing deleted (answer y, or pass --yes)");
                    self.report_stale(&repos);
                    return ExitCode::SUCCESS;
                }
            }
        }
        let mut rc = ExitCode::SUCCESS;
        let mut rows = Vec::new();
        for row in &plan {
            // A worktree with work in it is left for the single-branch form
            // with --discard; --yes answers the plan, not for those files.
            if let Some(held) = row.held {
                rows.push([row.name().to_string(), row.branch.clone(), held.to_string(), row.unlanded.clone()]);
                continue;
            }
            safe_println!("== {} {}", row.repo.trim_end_matches('/'), row.branch);
            // Listed again for each row: an earlier row's cleanup in the
            // same repo has removed a worktree since pass 1 read it.
            let cleaned = match worktree::list(&row.repo) {
                Ok(listing) => self.cleanup_branch(&row.repo, &row.branch, &listing),
                Err(e) => {
                    eprintln!("merge-cleanup: {e}");
                    false
                }
            };
            let verdict = if !cleaned {
                rc = ExitCode::FAILURE;
                "FAILED".to_string()
            } else if self.claim_clear_failed || self.remote_delete_failed {
                rc = ExitCode::FAILURE;
                partly_done("cleaned", self.remote_delete_failed, self.claim_clear_failed)
            } else {
                "cleaned".to_string()
            };
            rows.push([row.name().to_string(), row.branch.clone(), verdict, row.unlanded.clone()]);
        }
        safe_println!();
        safe_println!("sweep summary");
        if rows.is_empty() {
            safe_println!("  nothing merged to clean up under {root}");
        } else {
            print_table(&rows);
        }
        self.report_stale(&repos);
        self.close_removed_herdr_workspaces();
        rc
    }

    /// `--reap`: one repo's own `implement-*` workspaces, each torn down by
    /// the single-branch path above, unchanged. Dry run by default — the
    /// opposite of the other two forms — because it acts on workspaces
    /// nobody named. It never discards and never forces: a workspace the
    /// single-branch guards would refuse is named and skipped, which is the
    /// safety property, not an obstacle.
    fn reap(&mut self, repo: &str, yes: bool) -> ExitCode {
        // Every git call anchors at the primary checkout, never at the path
        // the run was pointed at: with no --repo that path is the cwd, and a
        // run started inside a workspace would `git -C` its way into the
        // directory it had just removed — reaping one workspace and then
        // calling every workspace after it unmerged. A repo whose primary
        // checkout git cannot name stops the run: a failed listing is not
        // "nothing to reap".
        let listing = match worktree::list(repo) {
            Ok(w) => w,
            Err(e) => return die(e),
        };
        let anchor = listing.primary().to_string();
        let root = worktrees_root(&anchor);
        let candidates = implement_workspaces(&listing);
        if candidates.is_empty() {
            safe_println!("nothing to reap under {root}");
            return ExitCode::SUCCESS;
        }
        // --dry-run wins over --yes: the safer of two answers about whether
        // to remove is the one a run that was given both should take.
        let act = yes && !self.dry;
        let header = if act { "reap plan" } else { "reap plan (dry run)" };
        safe_println!("{header}: {} implement-* workspace(s) under {root}", candidates.len());
        // The plan: every workspace and its disposition, before any of them
        // is touched, so a removal never runs ahead of its own report.
        let mut plan = Vec::new();
        for (wt, branch) in candidates {
            let held = self.reap_hold(&anchor, &wt, &branch);
            safe_println!("  {wt}  {}", held.as_deref().unwrap_or(if act { "to reap" } else { "would reap" }));
            plan.push((wt, branch, held));
        }
        // Pass 2 — the cleanup, through the single-branch path unchanged: it
        // re-runs every guard the plan only read, so a workspace that went
        // live or dirty since pass 1 still refuses.
        let mut rc = ExitCode::SUCCESS;
        let (mut reaped, mut ready, mut skipped, mut failed) = (0, 0, 0, 0);
        let mut verdicts = Vec::new();
        for (wt, branch, held) in plan {
            let verdict: String = match held {
                Some(held) => {
                    skipped += 1;
                    held
                }
                None if !act => {
                    ready += 1;
                    continue;
                }
                None => {
                    safe_println!("== {anchor} {branch}");
                    match self.reap_one(&anchor, &wt, &branch) {
                        Reaped::Gone(word) => {
                            reaped += 1;
                            word
                        }
                        Reaped::PartlyGone(word) => {
                            reaped += 1;
                            rc = ExitCode::FAILURE;
                            word
                        }
                        // A guard that refused between the plan and the
                        // removal is an answer, not a failure — the same
                        // reading --sweep gives a "dirty, not removed" row.
                        Reaped::Refused(held) => {
                            skipped += 1;
                            format!("{held} (refused at removal)")
                        }
                        Reaped::Failed => {
                            failed += 1;
                            rc = ExitCode::FAILURE;
                            "FAILED".into()
                        }
                    }
                }
            };
            // A dry run's plan above already said this about every
            // workspace; only the run that acted has anything to repeat.
            if act {
                verdicts.push((wt, verdict));
            }
        }
        let counts = if act {
            format!("{reaped} reaped, {skipped} skipped")
        } else {
            format!("{ready} would be reaped, {skipped} skipped (dry run; --yes removes)")
        };
        let counts = if failed > 0 { format!("{counts}, {failed} failed") } else { counts };
        safe_println!();
        safe_println!("reap summary: {counts}");
        for (wt, verdict) in verdicts {
            safe_println!("  {wt}  {verdict}");
        }
        self.close_removed_herdr_workspaces();
        rc
    }

    fn reap_one(&mut self, anchor: &str, wt: &str, b: &str) -> Reaped {
        // The plan named this workspace, but `cleanup_branch` resolves the
        // branch for itself. A branch moved between the two would put a
        // worktree the plan never listed — one outside .claude/worktrees/
        // included — in reach of the removal, so the scope is proved again
        // here, at the destructive call, and not only at enumeration. A
        // branch whose worktree simply went away still cleans up: there is
        // nothing left to remove out of scope. The primary checkout counts
        // as a holder: it is not a removal target, but a branch moved into
        // it is still not the branch the plan named, and `cleanup_branch`
        // would switch it off and delete it. A listing `git worktree list`
        // could not produce is not "no holder" either: read that way, it
        // reaped a branch this re-check could no longer actually vouch for,
        // so it refuses instead.
        let listing = match worktree::list(anchor) {
            Ok(w) => w,
            Err(e) => return Reaped::Refused(format!("could not list worktrees, not removed: {e}")),
        };
        if let Some(now) = listing.holding(b)
            && now != wt
        {
            return Reaped::Refused(format!("moved since the plan, not removed: {now} now holds {b}"));
        }
        // The same listing the scope was just proved on is the one the
        // cleanup acts on, so nothing can move between the two reads.
        if !self.cleanup_branch(anchor, b, &listing) {
            // Which guard refused is on stderr already; ask again what holds
            // the workspace, so a refusal reads as one rather than as a
            // failure of the run.
            return match self.reap_hold(anchor, wt, b) {
                Some(held) => Reaped::Refused(held),
                None => Reaped::Failed,
            };
        }
        if self.claim_clear_failed || self.remote_delete_failed {
            return Reaped::PartlyGone(partly_done("reaped", self.remote_delete_failed, self.claim_clear_failed));
        }
        Reaped::Gone("reaped".into())
    }

    /// Why the reaper leaves a workspace alone, if it does: the three
    /// refusals the single-branch path makes, plus this run's own cwd, read
    /// before anything is removed so the disposition line says what a
    /// removal would do. It changes nothing on disk — `is_merged` does ask
    /// the tracker and fetch, so it is not free, only harmless.
    fn reap_hold(&self, anchor: &str, wt: &str, b: &str) -> Option<String> {
        if in_tree(&cwd_path(), &resolved(wt)) {
            return Some("this run's own directory, not removed".into());
        }
        let landed = self.is_merged(anchor, b).is_some();
        if !landed && self.moot_without_commits(anchor, b).is_none() {
            return Some("not merged, not removed".into());
        }
        match WorktreeFiles::read(wt, anchor) {
            None => return Some("unreadable, not removed: git status failed".into()),
            Some(mut files) => {
                // Only a landed branch's scratch goes unasked, as in a single
                // removal: a no-commit branch is not landed.
                if landed {
                    files.drop_scratch();
                }
                if files.is_dirty() {
                    return Some(format!("dirty, not removed: {}", files.dirty_text()));
                }
            }
        }
        let live = self.occupancy(wt).live_items();
        (!live.is_empty()).then(|| format!("live session, not removed: {}", live.join(", ")))
    }

    /// Step 2 — is this branch actually merged? The tracker is the
    /// authority: a squash merge leaves none of the branch's commits in the
    /// default branch, so an ancestor test alone would call every squashed
    /// branch unmerged. But a merged PR proves only the sha it merged at: a
    /// branch that kept going after its PR is merged up to that head and
    /// unlanded past it, so the tip must equal a merged PR's head. (A sweep
    /// once took "a PR from this branch once merged" as merged and deleted
    /// 87 unlanded commits.) Without gh, fall back to the ancestor test —
    /// fetching first, since it reads origin/<default> and a stale ref
    /// there deletes a branch that is not merged.
    ///
    /// A slice lands on its spec's integration branch first: the base
    /// `implement-dispatch` recorded, `spec-<p>`, counts as a landing
    /// alongside the default branch. Only those two do — a PR into any
    /// other base, or a lone ticket's PR into some `spec-*`, is not this
    /// branch's landing.
    fn is_merged(&self, path: &str, b: &str) -> Option<Merged> {
        let default = default_branch(Path::new(path));
        let slice_of = recorded_spec_base(path, b);
        if on_path("gh")
            && let Some(slug) = origin_slug(Path::new(path))
        {
            let tip = quiet_stdout("git", &["-C", path, "rev-parse", "--verify", "-q", &format!("refs/heads/{b}")])
                .unwrap_or_default();
            let prs = quiet_stdout(
                "gh",
                &[
                    "pr", "list", "--repo", &slug, "--head", b, "--state", "merged", "--json", "number,headRefOid,baseRefName", "--jq",
                    r#".[] | "\(.number) \(.headRefOid) \(.baseRefName)""#,
                ],
            )
            .unwrap_or_default();
            let mut own_work: Option<bool> = None;
            for line in prs.lines() {
                let mut f = line.split_whitespace();
                let (n, h, into) = (f.next().unwrap_or(""), f.next().unwrap_or(""), f.next().unwrap_or(""));
                if h.is_empty() {
                    continue;
                }
                // A PR head the local tip is behind (`gh pr update-branch` moved
                // the remote) still holds every commit of the tip, so it is the
                // tip's landing; a tip past or beside it is not. `h` may be a
                // commit only origin holds, so fetch first, once; a fresh branch
                // is an ancestor of everything, so it needs work of its own.
                if h != tip {
                    let own = *own_work.get_or_insert_with(|| {
                        quiet_ok("git", &["-C", path, "fetch", "-q", "origin"]);
                        !tip.is_empty() && has_own_work(path, b)
                    });
                    if !(own && quiet_ok("git", &["-C", path, "merge-base", "--is-ancestor", &tip, h])) {
                        continue;
                    }
                }
                let slice = slice_of.as_deref() == Some(into);
                if into == default || slice {
                    return Some(Merged { at: h.to_string(), by: format!("PR #{n}"), pr: Some(n.to_string()), slice });
                }
                // Said, so the refusal below does not read as "no PR merged":
                // GitHub shows this one merged, into a base that is no landing.
                let landing = slice_of.as_deref().map_or(format!("which is not {default}, and {b} has no recorded spec base"), |s| format!("which is neither {default} nor its recorded base {s}"));
                eprintln!("merge-cleanup: PR #{n} merged {b} into {into}, {landing}");
            }
        }
        quiet_ok("git", &["-C", path, "fetch", "-q", "origin"]);
        if !has_own_work(path, b) {
            return None;
        }
        let landings = std::iter::once((default, false)).chain(slice_of.map(|s| (s, true)));
        for (into, slice) in landings {
            let base = format!("origin/{into}");
            if quiet_ok("git", &["-C", path, "merge-base", "--is-ancestor", b, &base]) {
                let at = quiet_stdout("git", &["-C", path, "rev-parse", &base]).unwrap_or_default();
                return Some(Merged { at, by: base, pr: None, slice });
            }
        }
        None
    }

    /// A branch `is_merged` refused that has nothing to lose: its ticket,
    /// `implement-<n>`'s, is closed, and neither `refs/heads/<b>` nor a
    /// fetched `origin/<b>` holds a commit past `origin/<base>`, the
    /// recorded spec base else the default branch. The remote tip counts
    /// because step 5 deletes it and only the local tip is recorded under
    /// `refs/deleted`. The sentence naming those facts, or `None` when any
    /// does not read as true: an unreadable ticket, count or ref is never
    /// "moot". A branch with a commit ahead keeps the refusal and `--force`.
    fn moot_without_commits(&self, path: &str, b: &str) -> Option<String> {
        let n = ticket_number(b)?;
        if !on_path("gh") {
            return None;
        }
        let slug = origin_slug(Path::new(path))?;
        if lane::issue_state::read(&slug, n)?.state != "CLOSED" {
            return None;
        }
        let base = recorded_spec_base(path, b).unwrap_or_else(|| default_branch(Path::new(path)));
        let none_ahead = |tip: &str| {
            quiet_stdout("git", &["-C", path, "rev-list", "--count", &format!("origin/{base}..{tip}")]).is_some_and(|c| c.trim() == "0")
        };
        if !none_ahead(&format!("refs/heads/{b}")) {
            return None;
        }
        let remote = format!("refs/remotes/origin/{b}");
        if quiet_ok("git", &["-C", path, "rev-parse", "--verify", "-q", &remote]) && !none_ahead(&remote) {
            return None;
        }
        Some(format!("#{n} is closed and {b} has no commits ahead of {base}"))
    }

    /// Step 4's delete. `-d` first: it is the honest question, and it
    /// succeeds on a real merge. A squash merge leaves the branch unmerged in
    /// git's eyes, so fall back to `-D` — step 2 has already proved the merge.
    fn delete_local(&self, path: &str, b: &str) -> bool {
        if self.dry {
            safe_println!("would delete local branch {b}");
            return true;
        }
        // The tip goes under refs/deleted first, so a wrong verdict is undone
        // with `git branch` rather than reflog forensics. A ref, not a note,
        // so the objects stay reachable past reflog expiry and gc. Keyed by
        // the tip's short sha: refs/deleted/foo would block a later
        // refs/deleted/foo/bar, and a second delete of the same name would
        // overwrite the tip the first record kept.
        let short = quiet_stdout("git", &["-C", path, "rev-parse", "--short", &format!("refs/heads/{b}")]).unwrap_or_default();
        let record = format!("refs/deleted/{b}@{short}");
        let failure = match lane::runner::run("git", &["-C", path, "update-ref", &record, &format!("refs/heads/{b}")]) {
            Ok(out) if out.success => None,
            Ok(out) => Some(out.combined),
            Err(e) => Some(e.to_string()),
        };
        if let Some(why) = failure {
            eprintln!("merge-cleanup: could not record the tip of {b} at {record}, so it was not deleted: {why}");
            return false;
        }
        safe_println!("recorded the tip of {b} at {record} (git branch {b} {record} restores it)");
        let deleted = if quiet() { quiet_ok("git", &["-C", path, "branch", "-d", b]) } else { quiet_stderr_ok("git", &["-C", path, "branch", "-d", b]) };
        if deleted {
            safe_println!("deleted local branch {b}");
            return true;
        }
        safe_println!("deleting local branch {b} with -D (the squash merge left it unmerged)");
        run_status("git", &["-C", path, "branch", "-D", b])
    }

    /// Steps 3-6 for one branch. `listing` is the caller's one read of `git
    /// worktree list` for this cleanup (a listing git could not produce has
    /// already stopped the caller, so nothing here guesses which checkout
    /// holds what).
    fn cleanup_branch(&mut self, path: &str, b: &str, listing: &Worktrees) -> bool {
        // Reset here, not by each caller: every path through this function
        // that reaches step 5 or 7 can set either flag, and a caller doing
        // several branches (the sweep) must not read a previous branch's
        // failure onto this one.
        self.claim_clear_failed = false;
        self.remote_delete_failed = false;
        let primary = listing.primary();
        let default = default_branch(Path::new(path));
        if b == default {
            eprintln!("merge-cleanup: refusing to delete the default branch {b}");
            return false;
        }
        // Kept, not discarded: step 7 needs the PR this landing came from,
        // and by then the branch is deleted, so the tip it was matched on is
        // gone and the match cannot be redone.
        let merged = if self.force {
            safe_println!("--force: skipping the merged check for {b}");
            None
        } else {
            match self.is_merged(path, b) {
                None => match self.moot_without_commits(path, b) {
                    // Nothing on the branch to lose; the file guards below
                    // still run.
                    Some(why) => {
                        safe_println!("{why}: deleting it unasked");
                        None
                    }
                    None => {
                        eprintln!("merge-cleanup: {b} is not merged — nothing cleaned up (--force overrides)");
                        return false;
                    }
                },
                Some(m) => Some(m),
            }
        };

        // Step 3 — the workspace. A linked worktree holding the branch makes
        // `git branch -d` fail with "used by worktree", so it goes first, by
        // the path git itself reports — but never while a session is alive.
        if let Some(wt) = listing.linked_holding(b).map(str::to_string) {
            // Canonicalized here, before removal, while the directory still
            // exists to resolve — `remove_workspace` compares this against
            // `implement-dispatch`'s own canonicalized spelling, and after
            // `git worktree remove` below there is nothing left on disk to
            // canonicalize against.
            let wt_canonical = lane::workers::canonical_workspace_path(&wt);
            // Before the live-session guard, which closes idle panes: a
            // removal refused for its files must not have touched herdr.
            let Some(mut approved) = self.guard_files(&wt, primary, merged.is_some()) else {
                return false;
            };
            let Some(unlock) = self.guard_lock(&wt, listing) else {
                return false;
            };
            let Some(closed) = self.guard_live(&wt) else {
                return false;
            };
            self.removal_targets.push(wt.clone());
            #[cfg(debug_assertions)]
            if let Some(cmd) = env::var_os("MERGE_CLEANUP_AFTER_GUARDS") {
                // Test-only failpoint, absent from a release build: state
                // that appears after the guards passed.
                let _ = std::process::Command::new("sh").arg("-c").arg(cmd).status();
            }
            if !self.recheck(&wt, primary, &mut approved, &closed, merged.is_some()) {
                return false;
            }
            if !approved.kept.is_empty() && !self.keep_files(&wt, primary, &approved.kept) {
                return false;
            }
            if unlock && !self.step(&format!("unlocking the worktree at {wt}"), "git", &["-C", path, "worktree", "unlock", &wt]) {
                eprintln!("merge-cleanup: refusing to remove {wt} — could not unlock it");
                return false;
            }
            let scratch_names = collapse_nested_worktrees(&wt, &approved.scratch);
            // Inner first: `remove --force` on the parent deletes a nested
            // worktree's files but leaves it registered. Each is removed
            // against its own repo, which may not be this one.
            for n in approved.nested.iter().rev() {
                let git_dir = format!("--git-dir={}", n.common_dir);
                // A locked worktree needs --force twice; only --discard says
                // the lock may go.
                let mut args = vec![git_dir.as_str(), "worktree", "remove", "--force"];
                if self.discard {
                    args.push("--force");
                }
                args.push(&n.path);
                if !self.step(&format!("removing the nested worktree at {}", n.path), "git", &args) {
                    eprintln!("merge-cleanup: refusing to remove {wt} — could not remove the nested worktree at {}", n.path);
                    return false;
                }
            }
            if self.step(&format!("removing the linked worktree at {wt}"), "git", &["-C", path, "worktree", "remove", "--force", &wt]) {
                // After the removal, never before it: these went with the
                // worktree, so the line accounts for what was actually taken.
                let verb = if self.dry { "would remove" } else { "removing" };
                for dir in &approved.empty_dirs {
                    safe_println!("{verb} the empty ignored directory at {wt}/{}", dir);
                }
                if !approved.scratch.is_empty() {
                    // Every file, one per line, none capped: the loss is
                    // irreversible. Collapsed before the removal, which took
                    // the `.git` entries the collapse reads.
                    let verb = if self.dry { "would discard" } else { "discarded" };
                    safe_println!("{verb} {} scratch file(s) in {wt}:", approved.scratch.len());
                    for f in &scratch_names {
                        safe_println!("  {f}");
                    }
                }
                // A dispatch's controller/worker record is bookkeeping
                // alongside the workspace, not something worth its own
                // guard — a dry run announces the removal without doing it,
                // so it must not also announce clearing a record that is
                // still there.
                if !self.dry && lane::workers::remove_workspace(Path::new(&self.home), &wt_canonical) {
                    safe_println!("cleared the controller's worker record for {wt}");
                }
                self.removed_worktrees.push(wt);
            }
        }
        self.chatter_step("pruning stale worktree entries", "git", &["-C", path, "worktree", "prune"]);

        // Step 4 — the local branch. Git refuses to delete a branch a
        // checkout holds, so move the primary off it first.
        if head_of(primary).as_deref() == Some(b) {
            let switched = if quiet_ok("git", &["-C", primary, "show-ref", "-q", "--verify", &format!("refs/heads/{default}")]) {
                self.step(&format!("switching {primary} off {b} onto {default}"), "git", &["-C", primary, "checkout", "-q", &default])
            } else {
                self.step(
                    &format!("switching {primary} off {b} onto a fresh {default}"),
                    "git",
                    &["-C", primary, "checkout", "-q", "-b", &default, "--track", &format!("origin/{default}")],
                )
            };
            if !switched {
                return false;
            }
        }
        if quiet_ok("git", &["-C", path, "show-ref", "-q", "--verify", &format!("refs/heads/{b}")]) {
            if !self.delete_local(path, b) {
                return false;
            }
        } else {
            skip("the local branch delete", &format!("no local {b}"));
        }

        // Step 5 — the remote branch, if the merge did not already drop it.
        // A denied or failed delete (branch protection, a race) must fail the
        // run and say the remote branch is still there.
        match remote_branch(path, b) {
            RemoteBranch::Present => {
                if !self.step(&format!("deleting remote branch {b}"), "git", &["-C", path, "push", "origin", "--delete", b]) {
                    self.remote_delete_failed = true;
                    eprintln!("merge-cleanup: could not delete remote branch {b}; re-run: git -C {path} push origin --delete {b}");
                }
            }
            RemoteBranch::Absent => skip("the remote branch delete", &format!("origin has no {b}")),
            // A lookup that never answered is not "origin has no branch" —
            // read as one, the run exited 0 with the branch still on
            // origin. Same partial failure as a denied delete.
            RemoteBranch::Unknown => {
                self.remote_delete_failed = true;
                eprintln!("merge-cleanup: could not look up remote branch {b} on origin; re-run: git -C {path} push origin --delete {b}");
            }
        }

        // Step 6 — fast-forward the primary checkout, so the next branch
        // starts from the merge rather than from behind it.
        if head_of(primary).as_deref() == Some(default.as_str()) {
            self.fast_forward_and_rebuild(primary, &default);
        } else {
            skip("the fast-forward", &format!("{primary} is not on {default}"));
        }

        // Step 7 — the ticket. `merge-cleanup` was the only place in the
        // lane that never cleared a landed claim, so a closed ticket kept
        // showing in-progress and assigned. An open issue (part of a bigger
        // ticket, or reopened) is left alone. Still runs on a failed step 5:
        // the PR merged either way, so the claim clears regardless of
        // whether the remote branch did. A failed clear does not make this
        // call return false — the git cleanup above it already succeeded
        // (or, per step 5, mostly did), and `false` here means "the branch
        // and worktree are still there" to both callers (the sweep table's
        // "cleaned" word, and `main`'s gate on `report_stale`). It sets
        // `claim_clear_failed` instead, for the caller to fold into its own
        // exit code, same as `remote_delete_failed`.
        let (pr, slice) = merged.as_ref().map_or((None, false), |m| (m.pr.as_deref(), m.slice));
        self.claim_clear_failed = !self.clear_landed_claims(path, b, pr, slice);
        true
    }

    /// Clear `in-progress` and the assignee from every ticket this branch's
    /// merge landed. A clump is one worker, one branch, one PR closing
    /// several tickets, so the PR's `closingIssuesReferences` is the list —
    /// the branch's own ticket alone left the rest of a clump showing a
    /// stale claim, hand-cleared six times on one trial clump. The branch
    /// must still be a plain `implement-<n>` or a spec's `spec-<p>`: a branch the lane did not cut
    /// is not a claim this command owns. No gh or no origin: nothing to do,
    /// and `true`. A failed edit is different: git cleanup already
    /// succeeded by then, so this returns `false` — `cleanup_branch` reads
    /// that into `self.claim_clear_failed`, which is what actually fails
    /// the run's exit code — with the exact re-run command on stderr, since
    /// that command is the only record of the edit that still needs to
    /// happen.
    ///
    /// A slice landing on its spec's integration branch (`slice`) clears
    /// the branch's own ticket while it is still open: the integration PR
    /// into the default branch closes it later, and GitHub fills
    /// `closingIssuesReferences` only for a PR into the default branch, so
    /// the ticket stays open until then.
    fn clear_landed_claims(&self, path: &str, b: &str, pr: Option<&str>, slice: bool) -> bool {
        let Some(n) = claim_number(b) else { return true };
        let what = format!("clearing #{n}'s in-progress label and assignee");
        if !on_path("gh") {
            skip(&what, "gh is not on PATH");
            return true;
        }
        let Some(slug) = origin_slug(Path::new(path)) else {
            skip(&what, "no origin remote");
            return true;
        };
        // The union, ascending and each once: the tickets the merged PR
        // closes, plus the branch's own. The PR's closingIssuesReferences is
        // the clump's list and needs no bookkeeping of its own; keeping the
        // branch's ticket in the set whatever the PR says is what makes a PR
        // whose closing keyword never registered, and a --force run with no
        // merged PR to read, clear exactly what they cleared before clumps
        // existed. Sorted by length then text rather than by parsed number:
        // these are digit strings straight from a branch name, and a number
        // too long for u64 must not silently drop out of the set.
        let mut tickets: Vec<String> = vec![n.to_string()];
        let mut ok = true;
        match pr_closed_tickets(&slug, pr) {
            Ok(closed) => tickets.extend(closed.iter().map(u64::to_string)),
            // A lookup that failed is not a PR that closed nothing. Read as
            // one, it clears the branch's ticket, prints success and leaves
            // the rest of the clump claimed — the exact stale state clump
            // clearing exists to end. So the run fails, and the message
            // names the read to redo, because by now the branch is gone and
            // re-running merge-cleanup cannot repeat it.
            Err(why) => {
                ok = false;
                let pr = pr.unwrap_or("?");
                eprintln!(
                    "merge-cleanup: could not read which tickets PR #{pr} closes ({why}); any other ticket in \
                     its clump is still claimed — re-run: gh pr view {pr} --repo {slug} --json closingIssuesReferences"
                );
            }
        }
        tickets.sort_by(|a, b| a.len().cmp(&b.len()).then_with(|| a.cmp(b)));
        tickets.dedup();

        let mut cleared: Vec<String> = Vec::new();
        for t in &tickets {
            let open_ok = slice && t == n;
            match self.clear_one(&slug, t, open_ok) {
                Cleared::Done => cleared.push(format!("#{t}")),
                Cleared::Failed => ok = false,
                Cleared::Nothing => {}
            }
        }
        // Only a clump gets the summary: on a one-ticket PR the per-ticket
        // line above is already the whole report, and it is the line the
        // callers and tests read.
        if tickets.len() > 1 && !cleared.is_empty() {
            safe_println!("cleared {}", cleared.join(", "));
        }
        ok
    }

    /// One ticket's claim. A `gh issue view` that fails is reported, not
    /// treated as an open issue — an outage must not silently reproduce the
    /// stale claim this command exists to clear — but is still `Nothing`,
    /// since there was never a known edit to lose. `open_ok` clears an open
    /// issue too: a slice's own ticket, which its integration PR closes
    /// later.
    fn clear_one(&self, slug: &str, n: &str, open_ok: bool) -> Cleared {
        let what = format!("clearing #{n}'s in-progress label and assignee");
        let Some(issue) = lane::issue_state::read(slug, n) else {
            skip(&what, "gh issue view failed");
            return Cleared::Nothing;
        };
        if !(issue.state == "CLOSED" || open_ok) || !issue.has_label("in-progress") {
            return Cleared::Nothing;
        }
        let mut edit = vec!["issue", "edit", n, "--repo", slug, "--remove-label", "in-progress"];
        if !issue.assignees_csv.is_empty() {
            edit.push("--remove-assignee");
            edit.push(&issue.assignees_csv);
        }
        if !self.step(&what, "gh", &edit) {
            // "git cleanup completed" is only true when step 5 also
            // succeeded — said unconditionally, it would tell an operator
            // the branch was gone from origin when it wasn't.
            let cleanup_status =
                if self.remote_delete_failed { "git cleanup did not fully complete (the remote branch delete also failed)" } else { "git cleanup completed" };
            eprintln!(
                "merge-cleanup: {cleanup_status}, but could not clear #{n}'s in-progress label and assignee; re-run: gh {}",
                edit.join(" ")
            );
            return Cleared::Failed;
        }
        Cleared::Done
    }
}

enum Cleared {
    /// Nothing to do: the issue is still open (part of a bigger ticket, or
    /// reopened), it no longer carries `in-progress` (already cleared, and
    /// `gh issue edit` errors on a label a repo never defines), or it could
    /// not be read.
    Nothing,
    /// The label and the issue's assignees came off.
    Done,
    /// The edit failed. The caller folds this into the run's exit code; the
    /// re-run command is already on stderr.
    Failed,
}

struct PlanRow {
    repo: String,
    branch: String,
    unlanded: String,
    /// The file counts of the linked worktree holding the branch, if any.
    files: Option<String>,
    /// Why the sweep leaves this branch and its worktree alone, if it does.
    held: Option<&'static str>,
}

/// A sweep plan row's worktree counts and hold: the modified, untracked and
/// ignored counts of the linked worktree holding `b`, and a hold when it has
/// work a removal would lose — or when git cannot say whether it does. Row
/// only, never a removal target: a `listing` git could not produce (`None`)
/// prints an unheld row rather than an accurate "could not tell" one —
/// misleading, not destructive, since nothing downstream of this row
/// removes anything.
fn worktree_plan(listing: Option<&Worktrees>, b: &str) -> (Option<String>, Option<&'static str>) {
    let Some((wt, primary)) = listing.and_then(|w| Some((w.linked_holding(b)?, w.primary()))) else { return (None, None) };
    match WorktreeFiles::read(wt, primary) {
        None => (Some("git status failed".into()), Some("unreadable, not removed")),
        // Only merged branches are planned, so scratch is not work here.
        Some(mut f) => {
            f.drop_scratch();
            (Some(f.counts()), f.is_dirty().then_some("dirty, not removed"))
        }
    }
}

impl PlanRow {
    fn name(&self) -> &str {
        self.repo.trim_end_matches('/').rsplit('/').next().unwrap_or("")
    }
}

/// How far a branch is past the sha its merge proof covers — printed beside
/// every sweep deletion. Zero is the healthy case (a squash merge lands the
/// whole branch, so counting against main would show a number on every
/// row); anything else is a branch the proof does not cover, and must be
/// read. `n` is `?` when git cannot say.
fn unlanded_text(n: &str, by: &str) -> String {
    let plural = if n == "1" { "" } else { "s" };
    format!("{n} commit{plural} past {by}")
}

/// Each column padded to its widest cell, two spaces between columns, the
/// last column unpadded.
fn print_table(rows: &[[String; 4]]) {
    let mut widths = [0usize; 4];
    for row in rows {
        for (i, cell) in row.iter().enumerate() {
            let w = cell.chars().count() + if i == 0 { 2 } else { 0 };
            widths[i] = widths[i].max(w);
        }
    }
    for row in rows {
        let mut line = String::new();
        for (i, cell) in row.iter().enumerate() {
            let cell = if i == 0 { format!("  {cell}") } else { cell.clone() };
            if i == row.len() - 1 {
                line.push_str(&cell);
            } else {
                line.push_str(&format!("{cell:<width$}  ", width = widths[i]));
            }
        }
        safe_println!("{line}");
    }
}

/// The issues the merged PR `pr` closes, restricted to `slug`'s own repo. A
/// reference elsewhere is dropped and named on its own skip line: every edit
/// here goes out with `--repo <slug>`, so acting on that number would edit
/// an unrelated issue that happens to share it — and a claim this run is
/// leaving alone has to say so, or a cross-repo clump reads as cleared when
/// it is not.
///
/// One PR, named by the caller, not every merged PR the branch name ever
/// carried: a name is reused, and an earlier landing's tickets are not this
/// one's to unclaim. `is_merged` already picked the PR whose head is this
/// tip; this reads that one.
///
/// `Ok(vec![])` is GitHub's own answer that the PR closes nothing, and
/// `pr: None` — a `--force` run, or a merge proved by the ancestor test with
/// no PR to name — is the same: the caller falls back to the branch's own
/// ticket, as it did before clumps. `Err` is not that. The call failed, the
/// answer is not JSON, or it is JSON of the wrong shape: a
/// `closingIssuesReferences` that is not an array, or a reference with no
/// number. Those must not collapse into the empty answer — a cleanup that
/// cannot read the clump's list must not report success.
fn pr_closed_tickets(slug: &str, pr: Option<&str>) -> Result<Vec<u64>, String> {
    let Some(pr) = pr else { return Ok(Vec::new()) };
    // No owner/name to compare against means the same-repo filter below
    // cannot run, and every reference would be dropped in silence — the
    // same failure as an unreadable answer, so it is reported the same way.
    let Some((owner, name)) = slug.rsplit_once('/') else {
        return Err(format!("origin slug {slug} names no owner/name"));
    };
    let Some(out) = quiet_stdout("gh", &["pr", "view", pr, "--repo", slug, "--json", "closingIssuesReferences"]) else {
        return Err("gh pr view failed".into());
    };
    let Ok(body) = serde_json::from_str::<serde_json::Value>(&out) else {
        return Err("gh pr view answered something that is not JSON".into());
    };
    let Some(refs) = body.get("closingIssuesReferences").and_then(serde_json::Value::as_array) else {
        return Err("gh pr view answered no closingIssuesReferences array".into());
    };
    let mut tickets = Vec::new();
    for r in refs {
        let repo = r.get("repository");
        let r_name = repo.and_then(|v| v.get("name")).and_then(serde_json::Value::as_str).unwrap_or("");
        let r_owner = repo.and_then(|v| v.get("owner")).and_then(|v| v.get("login")).and_then(serde_json::Value::as_str).unwrap_or("");
        let Some(number) = r.get("number").and_then(serde_json::Value::as_u64) else {
            return Err("a closing reference has no issue number".into());
        };
        if (r_owner, r_name) != (owner, name) {
            skip(&format!("clearing {r_owner}/{r_name}#{number}"), &format!("another repo; this run only edits {slug}"));
            continue;
        }
        tickets.push(number);
    }
    Ok(tickets)
}

/// Does the branch hold work of its own: moved off its fork point by a
/// commit of its own, never a fast-forward sync? False, with the reason said,
/// otherwise: no ancestor test can show such a branch landed.
fn has_own_work(path: &str, b: &str) -> bool {
    let tip = quiet_stdout("git", &["-C", path, "rev-parse", "--verify", "-q", &format!("refs/heads/{b}")]).unwrap_or_default();
    match fork_point(path, b) {
        Some(fork) if !tip.is_empty() && tip != fork => {}
        Some(_) if !tip.is_empty() => {
            eprintln!("merge-cleanup: {b} is still at its fork point, so no ancestor test can show it landed");
            return false;
        }
        _ => {
            eprintln!("merge-cleanup: no fork point or tip could be read for {b}, so no ancestor test can show it landed");
            return false;
        }
    }
    if !has_own_commit(path, b) {
        eprintln!("merge-cleanup: no commit entry could be read in the reflog of {b}, so no ancestor test can show it landed");
        return false;
    }
    true
}

/// Move `from` to `to`, never over a file already there: rename, else copy
/// then remove (two filesystems). A source that cannot be removed after the
/// copy takes the copy back out, so the file is never in both places.
fn move_file(from: &Path, to: &Path) -> std::io::Result<()> {
    if to.symlink_metadata().is_ok() {
        return Err(std::io::Error::new(std::io::ErrorKind::AlreadyExists, "the destination already exists"));
    }
    if std::fs::rename(from, to).is_ok() {
        return Ok(());
    }
    std::fs::copy(from, to)?;
    std::fs::remove_file(from).inspect_err(|_| {
        let _ = std::fs::remove_file(to);
    })
}

/// The ignored path `f` under `e2e-artifacts/`, as `--keep-e2e-artifacts`
/// moves it: its path below that directory. None for anything else, and for
/// an ignored directory the walk could not read (a trailing `/`).
fn e2e_rest(f: &str) -> Option<&str> {
    f.strip_prefix("e2e-artifacts/").filter(|r| !r.is_empty() && !f.ends_with('/'))
}

/// Where `--keep-e2e-artifacts` puts the worktree's evidence.
fn keep_dest(wt: &str, primary: &str) -> std::path::PathBuf {
    let name = Path::new(wt).file_name().map_or_else(String::new, |n| n.to_string_lossy().into_owned());
    Path::new(primary).join("e2e-artifacts").join(format!("{name}-worktree"))
}

/// The spec integration branch `implement-dispatch` recorded `b` as a slice
/// of: `branch.<b>.base` when it reads `spec-<digits>`, the only base
/// dispatch records. Any other value is a key set by hand, and no slice.
/// `implement/fix_check.py`'s `SPEC_BASE` reads the same key with the same
/// shape; a change to one is a change to both.
fn recorded_spec_base(path: &str, b: &str) -> Option<String> {
    let base = quiet_stdout("git", &["-C", path, "config", "--get", &format!("branch.{b}.base")])?;
    digits_after("spec-", &base)?;
    Some(base)
}

/// What follows `prefix` in `s`, when it is a non-empty run of digits: the
/// one shape of `implement-<n>` and `spec-<p>` alike.
fn digits_after<'a>(prefix: &str, s: &'a str) -> Option<&'a str> {
    let n = s.strip_prefix(prefix)?;
    (!n.is_empty() && n.chars().all(|c| c.is_ascii_digit())).then_some(n)
}

/// Where `b` started: the sha `implement-dispatch` recorded in
/// `branch.<b>.forkpoint`, else the oldest entry of the branch's own reflog
/// for one dispatched before the key existed. `None` when neither reads.
fn fork_point(path: &str, b: &str) -> Option<String> {
    let sha = |s: String| (s.len() == 40 && s.chars().all(|c| c.is_ascii_hexdigit())).then_some(s);
    // A key that is set but is no sha is a malformed answer: not merged, not
    // a fall-through to the reflog.
    match quiet_stdout("git", &["-C", path, "config", "--get", &format!("branch.{b}.forkpoint")]) {
        Some(key) => sha(key),
        None => quiet_stdout("git", &["-C", path, "reflog", "show", "--format=%H", &format!("refs/heads/{b}")]).and_then(|log| log.lines().last().map(str::to_string)).and_then(sha),
    }
}

/// Whether `b`'s own reflog holds a commit entry: `commit:`, `commit
/// (amend):`, `commit (merge):`, `commit (initial):`. A fast-forward or
/// rebase sync writes `merge`/`rebase` entries, never `commit`. `false`
/// when the reflog cannot be read.
fn has_own_commit(path: &str, b: &str) -> bool {
    quiet_stdout("git", &["-C", path, "reflog", "show", "--format=%gs", &format!("refs/heads/{b}")]).is_some_and(|log| log.lines().any(|l| l.starts_with("commit")))
}

/// The ticket a plain `implement-<n>` branch was cut for: the digits after
/// `implement-`. `implement-spec-<n>` and any other branch name have no
/// ticket to clear.
fn ticket_number(b: &str) -> Option<&str> {
    digits_after("implement-", b)
}

/// The ticket whose claim a landed branch clears: `ticket_number`'s, or the
/// spec issue behind an integration branch `spec-<p>` (#1814). Only the claim
/// clear reads it: `moot_without_commits` keeps `ticket_number`, since a spec
/// branch is never a slice's moot ticket.
fn claim_number(b: &str) -> Option<&str> {
    ticket_number(b).or_else(|| digits_after("spec-", b))
}

enum Reaped {
    Gone(String),
    /// Gone, but a step after the removal did not run — `partly_done` words it.
    PartlyGone(String),
    /// A guard refused, and names itself.
    Refused(String),
    /// The cleanup failed with no guard holding the workspace.
    Failed,
}

/// The word for a branch whose git cleanup succeeded — the branch and
/// worktree are gone — but whose remote delete or claim clear did not
/// `verb` being the caller's own past tense for the cleanup. Shared by
/// --sweep and --reap so a half-done cleanup can never be called one thing
/// in one form's table and another in the other's, and so neither ever
/// reads like the branch survived; the exit code fails the run either way.
fn partly_done(verb: &str, remote_failed: bool, claim_failed: bool) -> String {
    match (remote_failed, claim_failed) {
        (true, true) => format!("{verb}, remote branch and claim not cleared"),
        (true, false) => format!("{verb}, remote branch not deleted"),
        (false, true) => format!("{verb}, claim not cleared"),
        (false, false) => unreachable!(),
    }
}

/// What `git ls-remote --exit-code --heads origin <b>` said.
enum RemoteBranch {
    Present,
    /// Exit 2: the lookup answered, and origin has no such ref.
    Absent,
    /// Any other failure — auth, an unreachable origin, a git that did not
    /// run: the lookup never answered.
    Unknown,
}

/// A lookup past its bound, or one that could not start, says why on
/// stderr before the caller reports the branch as unknown.
fn remote_branch(path: &str, b: &str) -> RemoteBranch {
    let args = ["-C", path, "ls-remote", "--exit-code", "--heads", "origin", b];
    match quiet_code_bounded("git", &args, env_ms_or("LANE_REMOTE_QUERY_TIMEOUT_MS", 60_000)) {
        Ok(Some(0)) => RemoteBranch::Present,
        Ok(Some(2)) => RemoteBranch::Absent,
        Ok(_) => RemoteBranch::Unknown,
        Err(e) => {
            eprintln!("merge-cleanup: {e}");
            RemoteBranch::Unknown
        }
    }
}

/// `var` in milliseconds, or `default_ms` when it is unset or not a number:
/// the bounds below, which a test shortens through the variable.
fn env_ms_or(var: &str, default_ms: u64) -> Duration {
    Duration::from_millis(env::var(var).ok().and_then(|v| v.parse().ok()).unwrap_or(default_ms))
}

/// This process's working directory, symlinks resolved. Empty when there is
/// none to read — a cwd that has itself been deleted — which `in_tree` then
/// matches nothing against.
fn cwd_path() -> String {
    env::current_dir().and_then(|p| p.canonicalize()).map(|p| p.display().to_string()).unwrap_or_default()
}

/// A path with its symlinks resolved, or as given when it cannot be. Both
/// sides of the cwd comparison go through this: git reports a worktree by
/// the path it was added under, which a repo reached through a symlink
/// spells differently from the cwd's resolved form.
fn resolved(p: &str) -> String {
    resolved_under(p).unwrap_or_else(|| p.to_string())
}

/// A path resolved for a containment test: symlinks followed, and a
/// directory that is already gone resolved through its parent — git still
/// registers a workspace whose folder was deleted, and that one is still a
/// candidate. `None` when not even the parent resolves, which is a path
/// this run cannot prove is inside anything.
fn resolved_under(p: &str) -> Option<String> {
    if let Ok(r) = std::fs::canonicalize(p) {
        return Some(r.display().to_string());
    }
    let path = Path::new(p);
    let parent = std::fs::canonicalize(path.parent()?).ok()?;
    Some(parent.join(path.file_name()?).display().to_string())
}

fn worktrees_root(primary: &str) -> String {
    format!("{primary}/.claude/worktrees")
}

/// The reaper's candidates: the linked worktrees in `listing` that sit under
/// the primary checkout's own `.claude/worktrees/` and hold a branch named
/// `implement-*`, as (worktree path, branch), in path order. Nothing outside
/// the repo can appear — `git worktree list` only ever reports the repo's
/// own — and a worktree elsewhere on disk is left out however its branch is
/// named.
fn implement_workspaces(listing: &Worktrees) -> Vec<(String, String)> {
    let Some(root) = resolved_under(&worktrees_root(listing.primary())) else { return Vec::new() };
    let mut found: Vec<(String, String)> = listing
        .linked()
        .iter()
        .filter_map(|w| Some((w.path.as_str(), w.branch.as_deref()?)))
        .filter(|(path, b)| {
            b.starts_with("implement-")
                // Both sides resolved, the same way the cwd hold resolves
                // them: a path that cannot be proved inside the root is not
                // a candidate. git records a worktree by its resolved path,
                // so this is the class closed rather than a hole plugged
                && resolved_under(path).is_some_and(|here| in_tree(&here, &root))
        })
        .map(|(path, b)| (path.to_string(), b.to_string()))
        .collect();
    found.sort();
    found
}

fn is_worktree_root(dir: &str) -> bool {
    quiet_stdout("git", &["-C", dir, "rev-parse", "--show-toplevel"]).as_deref() == Some(dir)
}

/// `dir` holds at least one entry, and every entry is a worktree's top.
fn holds_only_worktrees(dir: &str) -> bool {
    let Ok(entries) = std::fs::read_dir(dir) else { return false };
    let mut any = false;
    for e in entries {
        let Ok(e) = e else { return false };
        if !is_worktree_root(&e.path().display().to_string()) {
            return false;
        }
        any = true;
    }
    any
}

/// A step's command with its output passed through, but under `--quiet`
/// its stdout is dropped: its stderr, where a failure is reported, still
/// passes through. Bounded: a step is a `git` or `gh` mutation, a worktree
/// removal or a push among them, so the bound is generous headroom for a
/// large tree or a slow remote, not an expected latency. Past it the step
/// is killed, says so, and counts as failed.
fn run_status(program: &str, args: &[&str]) -> bool {
    status_bounded(program, args, quiet(), env_ms_or("LANE_STEP_TIMEOUT_MS", 300_000)).unwrap_or_else(|e| {
        eprintln!("merge-cleanup: {e}");
        false
    })
}

/// The non-hidden directories in `dir`, sorted, as paths. A missing `dir`
/// yields nothing.
fn subdirs(dir: &str) -> Vec<String> {
    let Ok(entries) = std::fs::read_dir(dir) else { return Vec::new() };
    let mut names: Vec<String> = entries
        .filter_map(Result::ok)
        .filter(|e| std::fs::metadata(e.path()).is_ok_and(|m| m.is_dir()))
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| !n.starts_with('.'))
        .collect();
    names.sort();
    names.into_iter().map(|n| format!("{dir}/{n}")).collect()
}

fn main() -> ExitCode {
    let a = match parse_args(env::args().skip(1)) {
        Parsed::Help => {
            safe_print!("{}", help_text());
            return ExitCode::SUCCESS;
        }
        Parsed::Err(e) => return die(e),
        Parsed::Args(a) => a,
    };
    QUIET.store(a.quiet, std::sync::atomic::Ordering::Relaxed);
    let mut c = Cleanup {
        dry: a.dry,
        force: a.force,
        discard: a.discard,
        keep_e2e: a.keep_e2e,
        unlock_agent: a.unlock_agent.clone(),
        home: env::var("HOME").unwrap_or_default(),
        removal_targets: Vec::new(),
        removed_worktrees: Vec::new(),
        claim_clear_failed: false,
        remote_delete_failed: false,
    };

    if a.sweep {
        // One reach per run: --sweep walks every repo under a root, --reap
        // one repo's own workspaces, and a line asking for both has not said
        // which.
        if a.reap {
            return die("--reap and --sweep are different forms");
        }
        if !a.branch.is_empty() || !a.pr.is_empty() {
            return die("--sweep takes no branch or PR");
        }
        if a.discard {
            return die("--discard takes one branch, not --sweep");
        }
        if a.keep_e2e {
            return die("--keep-e2e-artifacts takes one branch, not --sweep");
        }
        if a.unlock_agent.is_some() {
            return die("--unlock-agent takes one branch, not --sweep");
        }
        let root = if a.root.is_empty() { format!("{}/src", c.home) } else { a.root.clone() };
        if !Path::new(&root).is_dir() {
            return die(format!("no such root: {root}"));
        }
        return c.sweep(&root, a.yes);
    }

    let repo = if a.repo.is_empty() { env::current_dir().map(|p| p.display().to_string()).unwrap_or_default() } else { a.repo.clone() };
    if !quiet_ok("git", &["-C", &repo, "rev-parse", "--git-dir"]) {
        return die(format!("not a git repo: {repo}"));
    }

    if a.reap {
        if !a.branch.is_empty() || !a.pr.is_empty() {
            return die("--reap takes no branch or PR");
        }
        // The reaper has no override and never gains one: these two are the
        // ways the single-branch form skips a guard, and a run that acts on
        // workspaces nobody named must not be able to reach either.
        if a.discard {
            return die("--discard takes one branch, not --reap");
        }
        if a.keep_e2e {
            return die("--keep-e2e-artifacts takes one branch, not --reap");
        }
        if a.unlock_agent.is_some() {
            return die("--unlock-agent takes one branch, not --reap");
        }
        if a.force {
            return die("--force takes one branch, not --reap");
        }
        // --root is --sweep's reach. Silently ignored here, it would read as
        // a reaper pointed somewhere it never looks.
        if !a.root.is_empty() {
            return die("--root takes --sweep, not --reap");
        }
        return c.reap(&repo, a.yes);
    }

    let mut branch = a.branch.clone();
    if branch.is_empty() && !a.pr.is_empty() {
        let Some(slug) = origin_slug(Path::new(&repo)) else {
            return die(format!("no origin remote in {repo}"));
        };
        let pr = &a.pr;
        let out = std::process::Command::new("gh")
            .args(["pr", "view", pr, "--repo", &slug, "--json", "headRefName", "-q", ".headRefName"])
            .stderr(std::process::Stdio::inherit())
            .output();
        match out {
            Ok(o) if o.status.success() => branch = String::from_utf8_lossy(&o.stdout).trim_end_matches('\n').to_string(),
            _ => return die(format!("could not read PR #{pr}")),
        }
        if branch.is_empty() {
            return die(format!("PR #{pr} has no head branch"));
        }
        if !quiet() {
            safe_println!("PR #{pr} is {branch}");
        }
    }
    if branch.is_empty() {
        return die("name a branch, a PR number or URL, or pass --sweep");
    }
    // The one listing this cleanup reads: the dry run's blockers and every
    // step after them ask it, rather than each listing for itself.
    let listing = worktree::list(&repo);
    if a.dry {
        c.report_blockers(&repo, listing.as_ref(), &branch);
    }
    let ok = match &listing {
        Ok(listing) => c.cleanup_branch(&repo, &branch, listing),
        // A listing git cannot produce stops the run: with no primary to
        // anchor on, nothing knows which checkout holds what.
        Err(e) => {
            eprintln!("merge-cleanup: {e}");
            false
        }
    };
    if let (true, Ok(listing)) = (ok, &listing) {
        // report_stale is about this repo's other worktrees, not whether
        // the ticket's claim or its remote branch got cleared — it still
        // runs when git cleanup succeeded, even if claim_clear_failed or
        // remote_delete_failed will fail the exit.
        c.report_stale(&[(repo, listing.primary().to_string())]);
    }
    c.close_removed_herdr_workspaces();
    if ok && !c.claim_clear_failed && !c.remote_delete_failed { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}
