//! A test-only fake standing in for `gh` and `herdr`, invoked through PATH
//! entries named `gh` and `herdr` that point at this same binary — it picks
//! its role from argv[0]. Every call is appended to `$CALL_LOG` (when set)
//! as `<role> <args...>`, then checked against a typed allowlist of real
//! subcommands (from `gh --help` and herdr 0.9.0's `--help`) before any
//! scenario logic runs: a subcommand missing from that list is refused,
//! the lesson of a stub that accepted `herdr agent stop`, which does not
//! exist, hid a command that fails on the real machine. Scenario behavior
//! is driven by env vars, matching the bash stubs it replaces: GH_STATE,
//! GH_LABELS, HERDR_RUNNING, HERDR_NO_ROOT_PANE, HERDR_AGENT_TAKEN,
//! HERDR_STALL for implement-dispatch; GH_PR_HEADS, HERDR_AGENTS,
//! HERDR_WORKSPACES, HERDR_LIST_FAIL (only `agent list` fails), HERDR_FAIL, HERDR_PANE_CLOSE_FAIL, GH_ASSIGNEES,
//! GH_ISSUE_EDIT_FAIL, GH_PR_CLOSES, GH_PR_CLOSES_FAIL for merge-cleanup;
//! GH_PR_STATUS for controller-restore's `--json number,state` PR lookup;
//! GH_SUBISSUES_<n>, GH_PARENT_<n>, GH_NEEDS_INFO_LIST(_FAIL) and the `git`
//! role's GIT_BEFORE_PUSH for a spec's integration branch. A third role, `git`, is a passthrough proxy
//! to the real binary (`REAL_GIT`, an absolute path) rather than a
//! scenario stub, since replicating real git is not this fake's job;
//! `GIT_HANG`/`GH_HANG` make it or `gh` hang forever on a call whose args
//! contain the given substring, standing in for a hung subprocess so a
//! test can prove an OS-level bound actually fires. Never installed — see
//! install.sh.

use std::env;
use std::fs::OpenOptions;
use std::io::Write;
use std::path::Path;
use std::process::ExitCode;

const GH_TOP: &[&str] = &[
    "auth", "browse", "codespace", "discussion", "gist", "issue", "org", "pr", "project",
    "release", "repo", "skill", "cache", "run", "workflow", "co", "agent-task", "alias", "api",
    "attestation", "completion", "config", "copilot", "extension", "gpg-key", "label",
    "licenses", "preview", "ruleset", "search", "secret", "ssh-key", "status", "variable",
];
const GH_ISSUE_VERBS: &[&str] = &[
    "create", "list", "status", "close", "comment", "delete", "develop", "edit", "lock", "pin",
    "reopen", "transfer", "unlock", "unpin", "view",
];
const GH_PR_VERBS: &[&str] = &[
    "create", "list", "status", "checkout", "checks", "close", "comment", "diff", "edit",
    "lock", "merge", "ready", "reopen", "revert", "review", "unlock", "update-branch", "view",
];

const HERDR_TOP: &[&str] = &[
    "session", "status", "update", "channel", "server", "machine", "api", "workspace",
    "worktree", "tab", "notification", "agent", "pane", "integration", "completion", "config",
];
const HERDR_AGENT_VERBS: &[&str] = &[
    "list", "get", "read", "send-keys", "prompt", "rename", "focus", "wait", "attach", "start",
    "explain",
];
const HERDR_WORKTREE_VERBS: &[&str] = &["list", "create", "open", "remove"];
const HERDR_PANE_VERBS: &[&str] = &[
    "list", "current", "get", "layout", "process-info", "neighbor", "edges", "focus", "resize",
    "zoom", "read", "rename", "input", "split", "swap", "move", "close", "send-text",
    "send-keys", "wait-output", "run", "report-agent", "report-agent-session", "release-agent",
    "report-metadata",
];
const HERDR_WORKSPACE_VERBS: &[&str] = &["list", "create", "get", "focus", "rename", "report-metadata", "close"];
const HERDR_STATUS_VERBS: &[&str] = &["server", "client"];

/// A spec's slice count: GH_SUBISSUES_<n>, else GH_SUBISSUES, else 0.
fn subissue_total(n: &str) -> String {
    env::var(format!("GH_SUBISSUES_{n}")).or_else(|_| env::var("GH_SUBISSUES")).unwrap_or_else(|_| "0".into())
}

fn role_of(arg0: &str) -> String {
    Path::new(arg0).file_name().and_then(|f| f.to_str()).unwrap_or(arg0).to_string()
}

fn log(role: &str, args: &[String]) {
    let Ok(path) = env::var("CALL_LOG") else { return };
    let line = if args.is_empty() { role.to_string() } else { format!("{role} {}", args.join(" ")) };
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "{line}");
    }
}

fn gh_allowed(args: &[String]) -> bool {
    let Some(noun) = args.first() else { return true };
    if !GH_TOP.contains(&noun.as_str()) {
        return false;
    }
    match noun.as_str() {
        "issue" => args.get(1).is_some_and(|v| GH_ISSUE_VERBS.contains(&v.as_str())),
        "pr" => args.get(1).is_some_and(|v| GH_PR_VERBS.contains(&v.as_str())),
        _ => true,
    }
}

fn herdr_allowed(args: &[String]) -> bool {
    let Some(noun) = args.first() else { return true };
    if !HERDR_TOP.contains(&noun.as_str()) {
        return false;
    }
    match noun.as_str() {
        "agent" => args.get(1).is_some_and(|v| HERDR_AGENT_VERBS.contains(&v.as_str())),
        "worktree" => args.get(1).is_some_and(|v| HERDR_WORKTREE_VERBS.contains(&v.as_str())),
        "pane" => args.get(1).is_some_and(|v| HERDR_PANE_VERBS.contains(&v.as_str())),
        "workspace" => args.get(1).is_some_and(|v| HERDR_WORKSPACE_VERBS.contains(&v.as_str())),
        "status" => match args.get(1) {
            None => true,
            Some(v) if v.starts_with("--") => true,
            Some(v) => HERDR_STATUS_VERBS.contains(&v.as_str()),
        },
        _ => true,
    }
}

fn env_flag(name: &str) -> bool {
    env::var(name).is_ok_and(|v| !v.is_empty())
}

/// `GH_VIEW_BARRIER_DIR`: `implement_dispatch` reads a ticket twice — once in
/// the refusal pass, again as the reread immediately before its claim edit
/// (the actual critical section: the read the lock-vs-no-lock race is about).
/// Waiting at the first read leaves both dispatches free to run unsynchronized
/// all the way to that reread, so a witness built on it is timing-dependent,
/// not deterministic. This barrier instead holds each dispatch (keyed by
/// its parent pid) at its *second* view of a given ticket — the reread —
/// until two dispatches have reached theirs, or 3s; the first view of any
/// ticket passes straight through. Independent of any lock the dispatches
/// take, so a test can make two runs reach the reread within microseconds of
/// each other — released together, not literally simultaneously — and see
/// what the lock does to that.
fn view_barrier(n: &str) {
    let Ok(dir) = env::var("GH_VIEW_BARRIER_DIR") else { return };
    let ppid = std::fs::read_to_string("/proc/self/stat")
        .ok()
        .and_then(|s| s.rsplit_once(')').and_then(|(_, r)| r.split_whitespace().nth(1).map(str::to_string)))
        .unwrap_or_default();
    // Counted and marked per (pid, ticket): a clump reads several tickets in
    // one process, and a marker keyed on pid alone would have one ticket's
    // reread satisfy another's wait, silently disabling the barrier for
    // every ticket after the first.
    let count_file = std::path::Path::new(&dir).join(format!("{ppid}.{n}.views"));
    // A dropped write or an unreadable/garbage count here must not read as
    // "first view" — that fails the barrier open into no synchronization at
    // all, the exact silent-pass shape `docs/agents/defect-classes.md` class
    // 1 names, and this fake exists only to make that race deterministic
    // Test-only code: panic rather than swallow.
    let seen = match std::fs::read_to_string(&count_file) {
        Ok(s) if s.is_empty() => 1,
        Ok(s) => s.trim().parse::<u32>().unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: {count_file:?} held {s:?}, not a count: {e}")) + 1,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => 1,
        Err(e) => panic!("GH_VIEW_BARRIER_DIR: could not read {count_file:?}: {e}"),
    };
    std::fs::write(&count_file, seen.to_string()).unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not write {count_file:?}: {e}"));
    if seen != 2 {
        return;
    }
    // Reached at most once per (ppid, n): `seen` comes from a monotonically
    // increasing file-backed counter, so this branch runs on the one call
    // where it reads exactly 2 — no existence check needed to guard it.
    let mine = std::path::Path::new(&dir).join(format!("{ppid}.{n}.reread"));
    std::fs::write(&mine, "").unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not write {mine:?}: {e}"));
    // The two dispatches must be released within microseconds of each other,
    // or the first one released can read, decide and complete its edit
    // before the second even rereads — the same false "only one claimed"
    // outcome a coarse poll produces. A busy spin for the first ~50ms gets
    // that; past it, the lock-held path (where the second run never
    // arrives) falls back to a short sleep so the ordinary passing run does
    // not peg a core issuing read_dir syscalls for the whole 3s deadline.
    let suffix = format!(".{n}.reread");
    let is_reread_marker = |e: &std::fs::DirEntry| e.file_name().to_string_lossy().ends_with(&suffix);
    // A failed `read_dir`, or a failed read of one of its entries, must not
    // read as "count 0, keep waiting" — that is the same fail-open shape as
    // the count file above, just timing out instead of racing. Only the
    // deadline is a legitimate reason to stop waiting.
    let count = || {
        std::fs::read_dir(&dir)
            .unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not read_dir {dir:?}: {e}"))
            .map(|entry| entry.unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not read an entry of {dir:?}: {e}")))
            .filter(is_reread_marker)
            .count()
    };
    let spin_until = std::time::Instant::now() + std::time::Duration::from_millis(50);
    while count() < 2 && std::time::Instant::now() < spin_until {
        std::hint::spin_loop();
    }
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(3);
    while count() < 2 && std::time::Instant::now() < deadline {
        std::thread::sleep(std::time::Duration::from_micros(200));
    }
}

/// `GIT_HANG`/`GH_HANG`: when set to a non-empty substring found in this
/// call's joined args, sleeps forever instead of answering — standing in
/// for a hung `git`/`gh` subprocess. The caller's own OS-level timeout is
/// what ends the wait by killing this process's group; nothing here ever
/// returns on its own once triggered, so a test that fails to wire an
/// actual bound would simply hang instead of getting a false pass.
fn hangs_on(var: &str, args: &[String]) -> bool {
    match env::var(var) {
        Ok(pat) if !pat.is_empty() => args.join(" ").contains(&pat),
        _ => false,
    }
}

fn hang_forever() -> ! {
    loop {
        std::thread::sleep(std::time::Duration::from_secs(3600));
    }
}

/// Runs as `git`: a thin proxy over the real binary (`REAL_GIT`, an
/// absolute path — resolving `"git"` again here would just re-enter this
/// same proxy, since the fake dir sits ahead of the real PATH), unless
/// `GIT_HANG` names a substring of this call's args, in which case it hangs
/// instead of ever reaching the real git. Stdio is inherited, so a caller
/// piping this process's stdout/stderr (as `implement-dispatch`'s bounded
/// runner does) sees exactly what the real git would have written.
fn run_git(args: &[String]) -> ExitCode {
    if hangs_on("GIT_HANG", args) {
        hang_forever();
    }
    // No silent "git" fallback: this proxy sits ahead of the real git on
    // PATH, so resolving "git" by name here would just re-invoke this same
    // binary, forever, rather than reaching the real thing. A caller that
    // shadows "git" with this proxy owes it REAL_GIT; refuse loudly
    // instead of hanging on the caller's behalf.
    let Ok(real) = env::var("REAL_GIT") else {
        eprintln!("lane-fake: invoked as git with no REAL_GIT set; refusing rather than re-entering this proxy");
        return ExitCode::FAILURE;
    };
    // `GIT_BEFORE_PUSH`: a shell command run just before a `push` reaches
    // the real git, standing in for another session pushing between this
    // run's fetch and its push.
    if args.iter().any(|a| a == "push") {
        if let Ok(cmd) = env::var("GIT_BEFORE_PUSH") {
            let _ = std::process::Command::new("sh").args(["-c", &cmd]).status();
        }
    }
    match std::process::Command::new(&real).args(args).status() {
        Ok(status) => match status.code() {
            Some(0) => ExitCode::SUCCESS,
            Some(c) => ExitCode::from((c & 0xff) as u8),
            None => ExitCode::FAILURE,
        },
        Err(e) => {
            eprintln!("lane-fake: could not exec real git ({real}): {e}");
            ExitCode::FAILURE
        }
    }
}

fn run_gh(args: &[String]) -> ExitCode {
    if hangs_on("GH_HANG", args) {
        hang_forever();
    }
    let a0 = args.first().map(String::as_str).unwrap_or("");
    let a1 = args.get(1).map(String::as_str).unwrap_or("");
    if (a0, a1) == ("issue", "view") {
        // A clump's tickets differ from each other, so GH_ISSUE_<n> gives
        // one ticket its own `<state>\t<labels>\t<assignees>` row; an empty
        // one is the fake's "no issue" failure for that ticket alone. The
        // GH_STATE/GH_LABELS/GH_ASSIGNEES trio still answers every ticket
        // with no row of its own.
        let n = args.get(2).map(String::as_str).unwrap_or("");
        // `--json body` is the body read: GH_BODY_<n>, else GH_BODY.
        if args.iter().any(|a| a == "body") {
            if env::var(format!("GH_BODY_FAIL_{n}")).is_ok() {
                eprintln!("body read failed");
                return ExitCode::FAILURE;
            }
            // `GH_BODY_FLAKY_<n>=<k>` fails the first k body reads of ticket
            // n and answers the rest, counted in a file beside the call log.
            if let Some(k) = env::var(format!("GH_BODY_FLAKY_{n}")).ok().and_then(|v| v.parse::<u32>().ok()) {
                let counter = format!("{}.flaky-{n}", env::var("CALL_LOG").unwrap_or_default());
                let seen: u32 = std::fs::read_to_string(&counter).ok().and_then(|v| v.trim().parse().ok()).unwrap_or(0);
                let _ = std::fs::write(&counter, (seen + 1).to_string());
                if seen < k {
                    eprintln!("gh: Post \"https://api.github.com/graphql\": net/http: TLS handshake timeout");
                    return ExitCode::FAILURE;
                }
            }
            let body = env::var(format!("GH_BODY_{n}")).or_else(|_| env::var("GH_BODY")).unwrap_or_default();
            println!("{body}");
            return ExitCode::SUCCESS;
        }
        // `--json comments` is a spec's exploration-summary lookup:
        // GH_COMMENTS_<n>, else an issue with no comment;
        // GH_COMMENTS_FAIL_<n> fails the read.
        if args.iter().any(|a| a == "comments") {
            if env::var(format!("GH_COMMENTS_FAIL_{n}")).is_ok() {
                eprintln!("comment read failed");
                return ExitCode::FAILURE;
            }
            println!("{}", env::var(format!("GH_COMMENTS_{n}")).unwrap_or_else(|_| "{\"comments\":[]}".into()));
            return ExitCode::SUCCESS;
        }
        // `--json subIssuesSummary` is a spec's slice count:
        // GH_SUBISSUES_<n>, else GH_SUBISSUES, else 0, as gh answers an
        // issue with none; GH_SUBISSUES_FAIL_<n> fails the read.
        if args.iter().any(|a| a == "subIssuesSummary") {
            if env::var(format!("GH_SUBISSUES_FAIL_{n}")).is_ok() {
                eprintln!("sub-issue read failed");
                return ExitCode::FAILURE;
            }
            println!("{}", subissue_total(n));
            return ExitCode::SUCCESS;
        }
        let row = match env::var(format!("GH_ISSUE_{n}")) {
            Ok(row) => row,
            Err(_) => {
                let state = env::var("GH_STATE").unwrap_or_default();
                let labels = env::var("GH_LABELS").unwrap_or_default();
                let assignees = env::var("GH_ASSIGNEES").unwrap_or_default();
                format!("{state}\t{labels}\t{assignees}")
            }
        };
        if row.starts_with('\t') || row.is_empty() {
            eprintln!("no issue");
            return ExitCode::FAILURE;
        }
        // `GH_CLAIM_DIR` makes a claim stick: an edit adding in-progress
        // leaves `<dir>/<n>`, and a later view of that ticket carries the
        // label — what lets a test see two dispatches claim one ticket.
        // `GH_CLAIM_HIDE_UNTIL_EDIT=<n>` hides that ticket's claim from its
        // first view only, so the ticket reads free once and held after.
        let mut claimed = env::var("GH_CLAIM_DIR").is_ok_and(|d| std::path::Path::new(&d).join(n).exists());
        if let (Ok(dir), Ok(hide)) = (env::var("GH_CLAIM_DIR"), env::var("GH_CLAIM_HIDE_UNTIL_EDIT")) {
            let seen = std::path::Path::new(&dir).join(format!("{n}.viewed"));
            if hide == n && !seen.exists() {
                let _ = std::fs::write(&seen, "");
                claimed = false;
            }
        }
        let row = if claimed {
            let mut f: Vec<&str> = row.splitn(3, '\t').collect();
            f.resize(3, "");
            let labels = if f[1].is_empty() { "in-progress".to_string() } else { format!("{},in-progress", f[1]) };
            format!("{}\t{labels}\t{}", f[0], f[2])
        } else {
            row
        };
        // The claim decision above is captured before the barrier, not
        // after: releasing the barrier only unblocks the *return* of this
        // call, so both dispatches decide from state that existed before
        // either could possibly have edited — deciding after release left
        // a real (if narrow) gap where one process could read, decide,
        // spawn its edit and finish before the other's own post-release
        // read even ran.
        view_barrier(n);
        // Tab-delimited, matching lane::issue_state::read's `-q` query: a
        // label or login can hold a space but never a tab.
        println!("{row}");
    }
    // `api repos/<o>/<r>/issues/<n>/dependencies/blocked_by`: the open
    // blockers' numbers, one per line, from GH_BLOCKED_BY_<n> (space-
    // separated); GH_BLOCKED_BY_FAIL_<n> fails the read.
    let api_path = args.iter().skip(1).find(|a| a.starts_with("repos/")).map(String::as_str).unwrap_or("");
    let blockers_of = if a0 == "api" { api_path.strip_suffix("/dependencies/blocked_by").and_then(|p| p.rsplit('/').next()) } else { None };
    if let Some(n) = blockers_of {
        if env::var(format!("GH_BLOCKED_BY_FAIL_{n}")).is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        for b in env::var(format!("GH_BLOCKED_BY_{n}")).unwrap_or_default().split_whitespace() {
            println!("{b}");
        }
        return ExitCode::SUCCESS;
    }
    // `api --paginate --slurp repos/<o>/<r>/issues/<n>/sub_issues`:
    // GH_SUBISSUE_LIST_<n> is the pages verbatim, unset is as many open
    // unlabelled rows as the slice count below; GH_SUBISSUE_LIST_FAIL_<n>
    // fails the read.
    let listed = if a0 == "api" { api_path.strip_suffix("/sub_issues").and_then(|p| p.rsplit('/').next()) } else { None };
    if let Some(n) = listed {
        if env::var(format!("GH_SUBISSUE_LIST_FAIL_{n}")).is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        let unlisted = || {
            let rows: Vec<String> = (0..subissue_total(n).parse().unwrap_or(0))
                .map(|i: u32| format!("{{\"number\":{},\"state\":\"open\",\"labels\":[]}}", 9000 + i))
                .collect();
            format!("[[{}]]", rows.join(","))
        };
        println!("{}", env::var(format!("GH_SUBISSUE_LIST_{n}")).unwrap_or_else(|_| unlisted()));
        return ExitCode::SUCCESS;
    }
    // `api --paginate --slurp repos/<o>/<r>/issues?…labels=needs-info`:
    // GH_NEEDS_INFO_LIST is the pages verbatim, unset is none;
    // GH_NEEDS_INFO_LIST_FAIL fails the read.
    if a0 == "api" && api_path.contains("/issues?") && api_path.contains("labels=needs-info") {
        if env::var("GH_NEEDS_INFO_LIST_FAIL").is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        println!("{}", env::var("GH_NEEDS_INFO_LIST").unwrap_or_else(|_| "[[]]".into()));
        return ExitCode::SUCCESS;
    }
    // `api repos/<o>/<r>/issues/<n>/parent`: GH_PARENT_<n> is the parent's
    // number; unset is gh's own 404 for a ticket with no parent, and
    // GH_PARENT_FAIL_<n> any other failure.
    let parent_of = if a0 == "api" { a1.strip_suffix("/parent").and_then(|p| p.rsplit('/').next()) } else { None };
    if let Some(n) = parent_of {
        if env::var(format!("GH_PARENT_FAIL_{n}")).is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        return match env::var(format!("GH_PARENT_{n}")) {
            Ok(p) => {
                println!("{p}");
                ExitCode::SUCCESS
            }
            Err(_) => {
                eprintln!("gh: No parent issue found (HTTP 404)");
                ExitCode::FAILURE
            }
        };
    }
    if (a0, a1) == ("issue", "edit") {
        // A comma-separated list of the ticket numbers whose edit fails, so
        // a clump test can fail one ticket's edit among several.
        let which = env::var("GH_ISSUE_EDIT_FAIL").unwrap_or_default();
        let n = args.get(2).map(String::as_str).unwrap_or("");
        if which.split(',').any(|t| !t.is_empty() && t == n) {
            eprintln!("gh: issue edit failed");
            return ExitCode::FAILURE;
        }
        if let Ok(dir) = env::var("GH_CLAIM_DIR") {
            let claim = std::path::Path::new(&dir).join(n);
            if args.windows(2).any(|w| w[0] == "--add-label" && w[1] == "in-progress") {
                let _ = std::fs::write(&claim, "");
            }
            if args.windows(2).any(|w| w[0] == "--remove-label" && w[1] == "in-progress") {
                let _ = std::fs::remove_file(&claim);
            }
        }
        // `GH_ISSUE_EDIT_APPLIED_FAIL` names the tickets whose claim edit is
        // applied server-side and then reports an error (a 502 on the reply).
        let applied = env::var("GH_ISSUE_EDIT_APPLIED_FAIL").unwrap_or_default();
        if applied.split(',').any(|t| !t.is_empty() && t == n) && args.windows(2).any(|w| w[0] == "--add-label" && w[1] == "in-progress") {
            eprintln!("gh: HTTP 502");
            return ExitCode::FAILURE;
        }
    }
    if (a0, a1) == ("pr", "list") {
        return gh_pr_list(args);
    }
    if (a0, a1) == ("pr", "view") {
        let pr = args.get(2).map(String::as_str).unwrap_or("");
        if args.windows(2).any(|w| w[0] == "--json" && w[1].contains("closingIssuesReferences")) {
            let repo = args.windows(2).find(|w| w[0] == "--repo").map(|w| w[1].as_str()).unwrap_or("");
            return gh_pr_closes(pr, repo);
        }
        // PR 7 is caneff/merged-one, the bash stub's one resolvable PR.
        if pr != "7" {
            return ExitCode::FAILURE;
        }
        println!("caneff/merged-one");
    }
    ExitCode::SUCCESS
}

/// `pr list --head <b> --state merged --json ... --jq ...`: a merged PR #7
/// for each branch with a file under `$GH_PR_HEADS` (`/` spelled `__`)
/// holding the sha that PR merged at, and the base it merged into; nothing
/// for any other branch.
/// The `closingIssuesReferences` form is answered separately, from
/// `$GH_PR_CLOSES`.
fn gh_pr_list(args: &[String]) -> ExitCode {
    // `--base spec-<p> --state merged --json body`: the merged PRs' bodies
    // into an integration branch, from GH_MERGED_BODIES (GH_MERGED_FAIL
    // fails the read).
    if args.iter().any(|a| a == "--base") && !args.iter().any(|a| a == "--head") {
        if env_flag("GH_MERGED_FAIL") {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        println!("{}", env::var("GH_MERGED_BODIES").unwrap_or_default());
        return ExitCode::SUCCESS;
    }
    let head = args.windows(2).find(|w| w[0] == "--head").map(|w| w[1].as_str()).unwrap_or("");
    let jq = args.iter().any(|a| a == "--jq");
    let json_fields = args.windows(2).find(|w| w[0] == "--json").map(|w| w[1].as_str()).unwrap_or("");
    // `controller-restore` asks `--json number,state`, a different shape from
    // merge-cleanup's `--json number,headRefOid` below — routed on the field
    // list rather than a new flag, so the two fakes can never be confused for
    // each other by a caller that forgets to set the right env var.
    if is_status_json_shape(json_fields) {
        return gh_pr_list_status(head, jq);
    }
    let dir = env::var("GH_PR_HEADS").unwrap_or_default();
    let Ok(body) = std::fs::read_to_string(Path::new(&dir).join(head.replace('/', "__"))) else {
        if !jq {
            println!("[]");
        }
        return ExitCode::SUCCESS;
    };
    // One merged PR per line, `<number> <oid> [<base>]`, the base `main`
    // when the line names none. A line holding an oid alone is PR 7 into
    // main, the one-PR shape every fixture but the branch-name-reuse and
    // slice ones records.
    let prs: Vec<(String, String, String)> = body
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| match l.split_whitespace().collect::<Vec<_>>()[..] {
            [n, oid, base] => (n.to_string(), oid.to_string(), base.to_string()),
            [n, oid] => (n.to_string(), oid.to_string(), "main".to_string()),
            _ => ("7".to_string(), l.trim().to_string(), "main".to_string()),
        })
        .collect();
    if jq {
        for (n, oid, base) in &prs {
            println!("{n} {oid} {base}");
        }
    } else {
        let items: Vec<String> = prs
            .iter()
            .map(|(n, oid, base)| format!("{{\"number\":{n},\"headRefOid\":\"{oid}\",\"baseRefName\":\"{base}\"}}"))
            .collect();
        println!("[{}]", items.join(","));
    }
    ExitCode::SUCCESS
}

/// Whether `--json`'s field list is exactly `controller-restore`'s
/// `number,state` shape — not merely a list that happens to mention
/// `state`: a future `--json number,headRefOid,state` would otherwise
/// route here by accident and get the wrong fake's answer instead of
/// failing loud. Test-only code: panic rather than silently fall through
/// to `gh_pr_list`'s own `GH_PR_HEADS` shape, which would answer a
/// `state`-bearing request with `headRefOid` data no caller asked for.
fn is_status_json_shape(json_fields: &str) -> bool {
    if json_fields == "number,state" {
        return true;
    }
    if json_fields.split(',').any(|f| f == "state") {
        panic!("lane-fake: gh pr list --json {json_fields:?} mentions state but is not the exact number,state shape controller-restore uses");
    }
    false
}

/// `pr list --head <b> --state all --json number,state --jq '...'`:
/// `controller-restore`'s shape — the branch's most recent PR as
/// `<number> <STATE>` (`OPEN`/`MERGED`/`CLOSED`), from the first non-empty
/// line of `$GH_PR_STATUS/<branch-with-/-as-__>`; a missing file, an empty
/// file, or `GH_PR_STATUS` unset all mean no PR for that branch — the same
/// "nothing recorded, nothing to report" shape `gh_pr_list`'s own
/// `GH_PR_HEADS` uses above.
fn gh_pr_list_status(head: &str, jq: bool) -> ExitCode {
    let dir = env::var("GH_PR_STATUS").unwrap_or_default();
    let line = std::fs::read_to_string(Path::new(&dir).join(head.replace('/', "__")))
        .ok()
        .and_then(|body| body.lines().find(|l| !l.trim().is_empty()).map(str::to_string));
    let Some(line) = line else {
        if !jq {
            println!("[]");
        }
        return ExitCode::SUCCESS;
    };
    let (number, state) = parse_status_row(&line, head);
    if jq {
        println!("{number} {state}");
    } else {
        println!("[{{\"number\":{number},\"state\":\"{state}\"}}]");
    }
    ExitCode::SUCCESS
}

/// Parses one `$GH_PR_STATUS` fixture line as exactly `<number> <STATE>`.
/// Test-only code: panics rather than swallowing a malformed line — a
/// one-field line silently read as "no PR" (defect-classes class 1)
/// instead of failing the fixture that wrote it — and panics on a third
/// field too: a row like `152 OPEN extra` must fail the fixture that wrote
/// it, not silently drop the extra field.
fn parse_status_row(line: &str, head: &str) -> (String, String) {
    let mut fields = line.split_whitespace();
    let number = fields.next().unwrap_or_else(|| panic!("GH_PR_STATUS: {line:?} for {head:?} has no number field"));
    let state = fields.next().unwrap_or_else(|| panic!("GH_PR_STATUS: {line:?} for {head:?} has no state field"));
    if let Some(extra) = fields.next() {
        panic!("GH_PR_STATUS: {line:?} for {head:?} has a third field {extra:?} — expected exactly <number> <STATE>");
    }
    (number.to_string(), state.to_string())
}

/// `pr view <n> --json closingIssuesReferences`: PR `<n>` closes the tickets
/// listed in `$GH_PR_CLOSES/<n>`, one per line, each either `<number>` for a
/// ticket in the PR's own repo or `<owner>/<name>#<number>` for one
/// elsewhere. Keyed by PR number, not by branch: a branch name can carry
/// several merged PRs over its life, and only the one matching the landing
/// says what that landing closed. No file for the PR means it closes
/// nothing. A bare number's repository is `--repo`'s own slug, so the
/// caller's same-repo filter sees a match whatever the scratch origin is
/// named.
fn gh_pr_closes(pr: &str, repo: &str) -> ExitCode {
    // The ways the real call stops being an authoritative answer: it fails
    // outright, answers something that is not JSON, or answers JSON of the
    // wrong shape.
    match env::var("GH_PR_CLOSES_FAIL").unwrap_or_default().as_str() {
        "fail" => {
            eprintln!("gh: could not read the pull request");
            return ExitCode::FAILURE;
        }
        "garbage" => {
            println!("not json at all");
            return ExitCode::SUCCESS;
        }
        "wrong-shape" => {
            println!(r#"{{"closingIssuesReferences":"nope"}}"#);
            return ExitCode::SUCCESS;
        }
        "no-number" => {
            println!(r#"{{"closingIssuesReferences":[{{"repository":{{"name":"x","owner":{{"login":"y"}}}}}}]}}"#);
            return ExitCode::SUCCESS;
        }
        _ => {}
    }
    let dir = env::var("GH_PR_CLOSES").unwrap_or_default();
    let body = std::fs::read_to_string(Path::new(&dir).join(pr)).unwrap_or_default();
    let refs: Vec<String> = body
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|line| {
            let (slug, n) = match line.trim().split_once('#') {
                Some((slug, n)) => (slug, n),
                None => (repo, line.trim()),
            };
            let (owner, name) = slug.rsplit_once('/').unwrap_or(("", slug));
            format!(r#"{{"number":{n},"repository":{{"name":"{name}","owner":{{"login":"{owner}"}}}}}}"#)
        })
        .collect();
    println!(r#"{{"closingIssuesReferences":[{}]}}"#, refs.join(","));
    ExitCode::SUCCESS
}

/// Prints the file an env var names; nothing when it is unset or unreadable.
fn cat_env_file(var: &str) {
    if let Some(body) = env::var(var).ok().and_then(|p| std::fs::read_to_string(p).ok()) {
        print!("{body}");
    }
}

fn run_herdr(args: &[String]) -> ExitCode {
    let a0 = args.first().map(String::as_str).unwrap_or("");
    let a1 = args.get(1).map(String::as_str).unwrap_or("");
    if env_flag("HERDR_FAIL") {
        return ExitCode::FAILURE;
    }
    match (a0, a1) {
        ("agent", "list") if env_flag("HERDR_LIST_FAIL") => return ExitCode::FAILURE,
        ("agent", "list") => cat_env_file("HERDR_AGENTS"),
        ("workspace", "list") => cat_env_file("HERDR_WORKSPACES"),
        ("pane", "close") => {
            if args.get(2).is_some_and(|p| env::var("HERDR_PANE_CLOSE_FAIL").is_ok_and(|f| &f == p)) {
                return ExitCode::FAILURE;
            }
        }
        ("status", _) => {
            let running = if env::var("HERDR_RUNNING").as_deref() == Ok("true") { "true" } else { "false" };
            println!("{{\"server\":{{\"running\":{running}}}}}");
        }
        ("worktree", "open") => {
            if env_flag("HERDR_NO_ROOT_PANE") {
                println!("{{\"result\":{{\"workspace\":{{\"workspace_id\":\"w8\"}}}}}}");
            } else {
                println!(
                    "{{\"result\":{{\"workspace\":{{\"workspace_id\":\"w7\"}},\"root_pane\":{{\"pane_id\":\"w7:p1\"}}}}}}"
                );
            }
        }
        ("agent", "get") => {
            if env_flag("HERDR_AGENT_TAKEN") {
                println!("{{\"result\":{{\"agent\":{{\"name\":\"taken\"}}}}}}");
            } else {
                println!("{{\"error\":{{\"code\":\"agent_not_found\",\"message\":\"not found\"}}}}");
                return ExitCode::FAILURE;
            }
        }
        ("pane", "list") => {
            println!("{{\"result\":{{\"panes\":[{{\"pane_id\":\"w8:p3\"}}]}}}}");
        }
        // The pane's text: the last prompt sent, as a pane that took the brief
        // shows it; HERDR_READ_EMPTY is a pane the brief never reached,
        // HERDR_READ_FAIL a read that fails (printing the text too, so a
        // caller that ignores the exit status still sees the brief). Real
        // herdr refuses the scrollback sources of a working agent, which
        // every agent the dispatcher reads is, so only `visible` answers.
        ("agent", "read") => {
            let source = args.windows(2).find(|w| w[0] == "--source").map(|w| w[1].as_str()).unwrap_or("recent");
            if source != "visible" {
                println!("{{\"error\":{{\"code\":\"agent_not_idle\",\"message\":\"agent is working\"}}}}");
                return ExitCode::FAILURE;
            }
            let shown = if env_flag("HERDR_READ_EMPTY") {
                String::new()
            } else {
                env::var("CALL_LOG").ok().and_then(|log| std::fs::read_to_string(format!("{log}.prompt")).ok()).unwrap_or_default()
            };
            print!("{shown}");
            if env_flag("HERDR_READ_FAIL") {
                eprintln!("herdr: read failed");
                return ExitCode::FAILURE;
            }
        }
        // `HERDR_STALL_RESEND_OK`: the Enter the dispatcher resends is what
        // submits a typed brief, so only after one does the agent work.
        ("agent", "send-keys") => {
            if let Ok(log) = env::var("CALL_LOG") {
                let _ = std::fs::write(format!("{log}.entered"), "");
            }
        }
        ("agent", "wait") => {
            if herdr_stalled() {
                println!("{{\"error\":{{\"code\":\"agent_wait_timeout\",\"message\":\"never reached working\"}}}}");
                return ExitCode::FAILURE;
            }
        }
        ("agent", "prompt") => {
            if let (Ok(log), Some(text)) = (env::var("CALL_LOG"), args.get(3)) {
                let _ = std::fs::write(format!("{log}.prompt"), text);
            }
            if herdr_stalled() {
                println!(
                    "{{\"error\":{{\"code\":\"agent_prompt_stalled\",\"message\":\"no activity observed\"}},\"id\":\"cli:agent:prompt\"}}"
                );
                return ExitCode::FAILURE;
            }
        }
        _ => {}
    }
    ExitCode::SUCCESS
}

/// Whether the brief is still stuck unsubmitted: `HERDR_STALL`, cleared by an
/// Enter resend when `HERDR_STALL_RESEND_OK` is set too.
fn herdr_stalled() -> bool {
    if !env_flag("HERDR_STALL") {
        return false;
    }
    let entered = env::var("CALL_LOG").is_ok_and(|log| Path::new(&format!("{log}.entered")).exists());
    !(env_flag("HERDR_STALL_RESEND_OK") && entered)
}

fn main() -> ExitCode {
    let mut argv = env::args();
    let arg0 = argv.next().unwrap_or_default();
    let args: Vec<String> = argv.collect();
    let role = role_of(&arg0);
    log(&role, &args);

    let allowed = match role.as_str() {
        "gh" => gh_allowed(&args),
        "herdr" => herdr_allowed(&args),
        // A passthrough proxy to the real git (the hang tests use it): its
        // subcommand surface is git's own, not ours to allowlist.
        "git" => true,
        _ => {
            eprintln!("lane-fake: invoked as unknown role '{role}' (expected gh, herdr or git)");
            return ExitCode::FAILURE;
        }
    };
    if !allowed {
        eprintln!("lane-fake: {role} has no subcommand '{}'", args.join(" "));
        return ExitCode::FAILURE;
    }

    match role.as_str() {
        "gh" => run_gh(&args),
        "herdr" => run_herdr(&args),
        "git" => run_git(&args),
        _ => unreachable!(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn herdr_agent_stop_is_not_a_real_subcommand() {
        assert!(!herdr_allowed(&["agent".into(), "stop".into()]));
    }

    #[test]
    fn herdr_agent_prompt_is_allowed() {
        assert!(herdr_allowed(&["agent".into(), "prompt".into()]));
    }

    #[test]
    fn herdr_workspace_close_is_allowed_and_an_invented_verb_is_not() {
        assert!(herdr_allowed(&["workspace".into(), "close".into()]));
        assert!(!herdr_allowed(&["workspace".into(), "delete".into()]));
    }

    #[test]
    fn herdr_unknown_top_level_is_rejected() {
        assert!(!herdr_allowed(&["frobnicate".into()]));
    }

    #[test]
    fn gh_issue_view_is_allowed_and_repo_delete_is_not_confused_with_it() {
        assert!(gh_allowed(&["issue".into(), "view".into()]));
        assert!(!gh_allowed(&["issue".into(), "vaporize".into()]));
    }

    #[test]
    fn gh_unknown_top_level_is_rejected() {
        assert!(!gh_allowed(&["nonexistent".into()]));
    }

    #[test]
    fn is_status_json_shape_is_true_only_for_the_exact_field_list() {
        assert!(is_status_json_shape("number,state"));
        assert!(!is_status_json_shape("number,headRefOid"));
    }

    #[test]
    #[should_panic(expected = "mentions state but is not the exact number,state shape")]
    fn a_json_field_list_that_mentions_state_but_is_not_exactly_that_shape_panics() {
        is_status_json_shape("number,headRefOid,state");
    }

    #[test]
    fn parse_status_row_reads_exactly_two_fields() {
        assert_eq!(parse_status_row("152 OPEN", "b"), ("152".to_string(), "OPEN".to_string()));
    }

    #[test]
    #[should_panic(expected = "has a third field")]
    fn parse_status_row_panics_on_a_third_field() {
        parse_status_row("152 OPEN extra", "b");
    }

    #[test]
    #[should_panic(expected = "has no state field")]
    fn parse_status_row_panics_on_a_missing_state_field() {
        parse_status_row("152", "b");
    }
}
