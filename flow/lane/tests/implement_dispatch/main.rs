//! Contract tests for the `implement-dispatch` binary, against a scratch
//! origin/clone and the fake `gh`/`herdr` from `lane-fake`.

#[path = "../support/mod.rs"]
mod support;
mod blockers;
mod branch_only;
mod caps;
mod claim_lock;
mod claim_release;
mod clump;
mod controller;
mod exploration;
mod failed_read;
mod git_timeouts;
mod hooks;
mod hooks_foreign;
mod hooks_push;
mod integration;
mod needs_info;
mod node_install;
mod pre_commit;
mod refusals;
mod resume;
mod session;
mod spec_mode;
mod spec_run_cap;
mod subagent;
mod tier_and_run;
mod workspace;

use support::{default_scenario, out_text, with, Fixture};

fn refused(out: &std::process::Output, calls: &str, repo: &std::path::Path, n: &str, want: &str) -> bool {
    let text = out_text(out).to_lowercase();
    !out.status.success()
        && text.contains(&want.to_lowercase())
        && !calls.contains("worktree open")
        && !calls.contains("issue edit")
        && !std::path::Path::new(&format!("{}/.git/refs/heads/implement-{n}", repo.display())).exists()
        && !std::path::Path::new(&format!("{}/.git/refs/heads/spec-{n}", repo.display())).exists()
}

/// The mods folder every worker is started with: `--plugin-dir` on the
/// agent's own command line, because `herdr agent start` has no env channel.
fn mods(f: &Fixture) -> String {
    format!("{}/.agents/skills/flow/mods", f.home().display())
}

fn which(name: &str) -> std::path::PathBuf {
    let path = std::env::var("PATH").unwrap();
    std::env::split_paths(&path).map(|d| d.join(name)).find(|p| p.is_file()).unwrap()
}

const AGENT_395: &str = "sudokumaker-custom-constrain-395";

/// A real, live child process — what a real Claude session's pid would be,
/// so the registry file's alive check has something real to check.
fn spawn_live() -> std::process::Child {
    std::process::Command::new("sleep").arg("30").spawn().unwrap()
}

/// A step past the claim that fails through `Claim::fail`: a git whose
/// `worktree add` errors and delegates everything else to the real one. The
/// dispatch then prints the release line for every ticket.
fn failed_workspace_add(f: &Fixture, repo: &std::path::Path, n: &str, extra: &[(&str, &str)]) -> std::process::Output {
    let script = format!(
        "#!/bin/sh\ncase \"$*\" in *\"worktree add\"*) echo 'fatal: cannot add worktree' >&2; exit 1;; esac\nexec {} \"$@\"\n",
        which("git").display()
    );
    let path = f.tmp.path().join("bin/git");
    std::fs::write(&path, script).unwrap();
    let mut perms = std::fs::metadata(&path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&path, perms).unwrap();
    f.dispatch(&["--repo", repo.to_str().unwrap(), n], &with(&default_scenario(), extra))
}

const SLUG: &str = "caneff/sudokumaker-custom-constraints";

fn claim_line(n: &str) -> String {
    format!("gh issue edit {n} --repo {SLUG} --remove-label ready-for-agent --add-label in-progress --add-assignee @me")
}

fn prompt_line(f: &Fixture) -> String {
    f.calls().lines().find(|l| l.starts_with("herdr agent prompt")).unwrap_or_default().to_string()
}

fn claim_lock(f: &Fixture) -> std::path::PathBuf {
    f.home().join(".implement-dispatch-claim-caneff__claimrace.lock")
}

fn claim_edits(calls: &str, n: &str) -> usize {
    calls.lines().filter(|l| l.starts_with(&format!("gh issue edit {n} ")) && l.contains("--add-label in-progress")).count()
}

fn hooks_dir(repo: &std::path::Path) -> std::path::PathBuf {
    repo.join(".git/hooks")
}

/// A `core.hooksPath` that cannot be used is reported with its value, its
/// scope and the command that unsets it, not as a bare permission error.
/// Returns the refusal text; `set` installs the bad value and returns its path.
fn dispatch_on_a_bad_hooks_path(set: impl Fn(&Fixture, &std::path::Path) -> std::path::PathBuf) -> (std::path::PathBuf, std::path::PathBuf, String) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let bad_path = set(&f, &repo);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(!out.status.success(), "dispatch went ahead on an unusable hooksPath: {}", out_text(&out));
    (repo, bad_path, out_text(&out))
}

fn git_config(args: &[&std::ffi::OsStr]) {
    let out = std::process::Command::new("git").arg("config").args(args).output().unwrap();
    assert!(out.status.success(), "{}", out_text(&out));
}

fn set_local_hooks_path(path: &std::path::Path, repo: &std::path::Path) {
    git_config(&[std::ffi::OsStr::new("--file"), repo.join(".git/config").as_os_str(), "core.hooksPath".as_ref(), path.as_os_str()]);
}

fn assert_names_the_hooks_path(bad_path: &std::path::Path, scope: &str, unset: &str, text: &str) {
    assert!(text.contains(&format!("core.hooksPath is set to {}", bad_path.display())), "{text}");
    assert!(text.contains(&format!("({scope}, ")), "{text}");
    assert!(text.contains(&format!("unset it: {unset}")), "{text}");
}

/// Commits a foreign-email change in the dispatched worktree for ticket `n`
/// and asserts the guard still refuses it while a correctly-configured
/// commit still succeeds — the end-to-end proof that whatever foreign hook
/// was in place before dispatch, the guard runs regardless.
fn refuses_a_foreign_email_commit(repo: &std::path::Path, n: &str) {
    let wt = repo.join(".claude/worktrees").join(format!("implement-{n}"));
    std::fs::write(wt.join("g"), "x\n").unwrap();
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    git(&["add", "g"]);
    let bad = git(&["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(!bad.status.success(), "a foreign email committed: {}", out_text(&bad));
    assert!(
        String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"),
        "refused for a reason other than the guard: {}",
        out_text(&bad)
    );
    let good = git(&["commit", "-qm", "x"]);
    assert!(good.status.success(), "configured identity refused: {}", out_text(&good));
}

/// Rewrites the stand-in controller's registry record with a sessionId, so a
/// herdr agent's `agent_session.value` can name it.
fn give_controller_a_session_id(f: &Fixture, id: &str) {
    let pid = std::process::id() as i32;
    let stat = lane::proc_info::read_stat(pid).unwrap();
    std::fs::write(
        f.session_file(),
        format!(r#"{{"pid":{pid},"sessionId":"{id}","procStart":"{}","name":"skills-ctl"}}"#, stat.start),
    )
    .unwrap();
}

fn workers_file(f: &Fixture) -> std::path::PathBuf {
    f.home().join(".claude/sessions").join(format!("{}.workers.jsonl", std::process::id()))
}

/// Installs a `git` on `f`'s scratch PATH, ahead of the real one, that hangs
/// forever on `fetch` and delegates every other subcommand to the real git —
/// so the claim lock's own git calls (rev-parse, worktree list, branch
/// checks) still work and only the fetch stalls.
fn install_hanging_fetch_git(f: &Fixture) {
    let real_git = which("git");
    let script = format!(
        "#!/bin/sh\nfor a in \"$@\"; do\n  if [ \"$a\" = fetch ]; then\n    sleep 30\n    exit 1\n  fi\ndone\nexec {} \"$@\"\n",
        real_git.display()
    );
    let path = f.tmp.path().join("bin/git");
    std::fs::write(&path, script).unwrap();
    let mut perms = std::fs::metadata(&path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&path, perms).unwrap();
}

fn seed_run_file(f: &Fixture, dir: Option<&std::path::Path>, id: &str) {
    let dir = dir.map(std::path::Path::to_path_buf).unwrap_or_else(|| f.home().join(".cache/spec-run"));
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join(format!("{id}.json")), "{}").unwrap();
}

fn git_out(dir: &std::path::Path, args: &[&str]) -> String {
    let out = std::process::Command::new("git").arg("-C").arg(dir).args(args).output().unwrap();
    String::from_utf8(out.stdout).unwrap().trim().to_string()
}

fn origin_of(f: &Fixture, name: &str) -> std::path::PathBuf {
    f.tmp.path().join("github.com/caneff").join(format!("{name}.git"))
}

/// Pushes `branch` to origin one commit past origin/main, standing in for an
/// integration branch slices have already landed on; returns its sha.
fn push_integration_branch(repo: &std::path::Path, branch: &str) -> String {
    let run = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(repo).args(args).status().unwrap().success(), "git {args:?}");
    run(&["checkout", "-q", "-b", "landed-slice", "origin/main"]);
    std::fs::write(repo.join("slice"), "landed\n").unwrap();
    run(&["add", "slice"]);
    run(&["commit", "-qm", "a landed slice"]);
    run(&["push", "-q", "origin", &format!("landed-slice:refs/heads/{branch}")]);
    let sha = git_out(repo, &["rev-parse", "HEAD"]);
    run(&["checkout", "-q", "main"]);
    run(&["branch", "-q", "-D", "landed-slice"]);
    sha
}

const SPEC: &str = "spec,ready-for-agent";

/// One page of `issues/<n>/sub_issues`, as `gh api --paginate --slurp` prints it.
fn sub_issues(rows: &[(u32, &str, &str)]) -> String {
    let rows: Vec<String> = rows
        .iter()
        .map(|(n, state, label)| format!("{{\"number\":{n},\"state\":\"{state}\",\"labels\":[{{\"name\":\"{label}\"}}]}}"))
        .collect();
    format!("[[{}]]", rows.join(","))
}

/// One page of the open needs-info listing, as `gh api --paginate --slurp` prints it.
fn needs_info_list(rows: &[(u32, &str)]) -> String {
    let rows: Vec<String> = rows.iter().map(|(n, body)| format!("{{\"number\":{n},\"body\":{}}}", serde_json::to_string(body).unwrap())).collect();
    format!("[[{}]]", rows.join(","))
}

const BLOCKED_BODY: &str = "Do the thing.\n\n## Blocked by\n\n- #77\n";

fn spec_agents(k: usize) -> String {
    let rows: Vec<String> = (0..k).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"working"}}"#, 900 + i)).collect();
    format!("[{}]", rows.join(","))
}

fn spec_scenario() -> Vec<(&'static str, &'static str)> {
    with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent"), ("GH_SUBISSUES", "2")])
}

// ---- a repo's `.pre-commit-config.yaml` runs from the foreign slot (#1641) ----

const PRE_COMMIT_CONFIG: &str = "repos: []\n";

/// The first line of the script `pre-commit install` writes into a slot.
const PRE_COMMIT_OWN_SCRIPT: &str = "#!/usr/bin/env bash\n# File generated by pre-commit: https://pre-commit.com\n# ID: 138fd403232d2ddd5efb44317e38bf03\nINSTALL_PYTHON=/usr/bin/python3\n";

/// A `pre-commit` on its own PATH dir: logs its argv and stdin to `log`, and
/// exits with the number in `code` (so a test flips pass/fail between runs).
/// Returns (PATH value, code file, log file).
fn stub_pre_commit(f: &Fixture) -> (String, std::path::PathBuf, std::path::PathBuf) {
    let dir = f.tmp.path().join("stub-pc");
    std::fs::create_dir_all(&dir).unwrap();
    let (code, log) = (dir.join("code"), dir.join("log"));
    std::fs::write(&code, "0").unwrap();
    let script = format!(
        "#!/bin/sh\necho \"argv: $*\" >> {log}\ncat >> {log}\ncode=$(cat {code})\n[ \"$code\" = 0 ] || echo \"stub pre-commit: a hook failed\" >&2\nexit \"$code\"\n",
        log = log.display(),
        code = code.display()
    );
    let bin = dir.join("pre-commit");
    std::fs::write(&bin, script).unwrap();
    std::fs::set_permissions(&bin, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    (format!("{}:{}", dir.display(), std::env::var("PATH").unwrap()), code, log)
}

fn dispatch_with_config(f: &Fixture) -> std::path::PathBuf {
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::write(repo.join(".pre-commit-config.yaml"), PRE_COMMIT_CONFIG).unwrap();
    repo
}

fn git_in(wt: &std::path::Path, path: &str, args: &[&str]) -> std::process::Output {
    std::process::Command::new("git").env("PATH", path).arg("-C").arg(wt).args(args).output().unwrap()
}

const STALE_LANE_WRAPPER: &str = "#!/bin/sh\n# lane commit-identity guard wrapper (#934, an earlier build)\nexec \"$(dirname \"$0\")/commit-identity-guard\"\n";

/// A kept spec workspace as a stopped drain leaves it: the `spec-395` branch
/// checked out under `.claude/worktrees`, the herdr pane gone.
fn keep_spec_workspace(repo: &std::path::Path) -> std::path::PathBuf {
    let wt = repo.join(".claude/worktrees/spec-395");
    let st = std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "worktree", "add", "-q", "-b", "spec-395", wt.to_str().unwrap(), "main"])
        .status()
        .unwrap();
    assert!(st.success());
    wt
}

fn with_fast_retry<'a>(base: &[(&'a str, &'a str)]) -> Vec<(&'a str, &'a str)> {
    with(base, &[("LANE_READ_RETRY_PAUSE_MS", "10")])
}

/// `spec` spec runs and `workers` implement workers of `repo`, all `working`.
fn sessions_of(repo: &str, spec: usize, workers: usize) -> String {
    let specs = (0..spec).map(|i| format!("{repo}-spec-{}", 900 + i));
    let plain = (0..workers).map(|i| format!("{repo}-{}", 700 + i));
    let rows: Vec<String> = specs.chain(plain).map(|n| format!(r#"{{"name":"{n}","agent_status":"working"}}"#)).collect();
    format!("[{}]", rows.join(","))
}

/// A held slot is a dispatch that passed the count and has no agent yet: its
/// file is locked, as the running dispatch holds it.
fn hold_slot(f: &Fixture, agent: &str) -> std::process::Child {
    let dir = f.home().join(".implement-dispatch-slots");
    std::fs::create_dir_all(&dir).unwrap();
    let holder = std::process::Command::new("flock").arg(dir.join(agent)).args(["sleep", "5"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    holder
}

const DECLARED: &str = "# Dispatching workers\n\n- **Dispatch cap** (Chris, 2026-11-08): a controller has at most 2 workers out at once, and at most 1 whose tickets change the\n  same `*.user.js`; a new ticket waits for a slot.\n- **Other**: at most 99 workers.\n";

/// Commits `docs/agents/dispatch.md` on origin/main, the tree dispatch reads.
fn declare_cap(repo: &std::path::Path, text: &str) {
    let git = |a: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(repo).args(a).status().unwrap().success(), "git {a:?}");
    git(&["fetch", "-q", "origin"]);
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::create_dir_all(repo.join("docs/agents")).unwrap();
    std::fs::write(repo.join("docs/agents/dispatch.md"), text).unwrap();
    git(&["add", "docs/agents/dispatch.md"]);
    git(&["commit", "-qm", "cap"]);
    git(&["push", "-q", "origin", "main"]);
}

fn seed_waiver(f: &Fixture, id: &str, waivers: &str) {
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join(format!("{id}.json")), format!(r#"{{"waivers":{waivers}}}"#)).unwrap();
}

fn blocked_dispatch(waivers: &str, run: bool) -> (Fixture, std::process::Output, std::path::PathBuf) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_waiver(&f, "run-w", waivers);
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let mut args = vec!["--repo", repo.to_str().unwrap()];
    if run {
        args.extend(["--run", "run-w"]);
    }
    args.push("395");
    let out = f.dispatch(&args, &scenario);
    (f, out, repo)
}

/// A dispatch of slice #395 of spec #500 in `--subagent` mode, run `run-1`.
fn subagent_slice(extra: &[(&'static str, &'static str)], args: &[&str]) -> (Fixture, std::path::PathBuf, std::process::Output) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_PARENT_396", "500")]), extra);
    let mut argv = vec!["--repo", repo.to_str().unwrap(), "--subagent"];
    argv.extend(args);
    let out = f.dispatch(&argv, &scenario);
    (f, repo, out)
}

/// The slice prompt `--subagent` prints: the report's last line.
fn printed_prompt(out: &std::process::Output) -> String {
    support::stdout(out).lines().last().unwrap_or("").to_string()
}

// #2363: `--spec <n> --branch-only` is the integration-branch step on its own,
// for a run started by typing `/implement-spec`.
const BRANCH_REPO: &str = "sudokumaker-custom-constraints";

/// A `--branch-only` run over spec #395 with `extra` over the multi-slice
/// spec scenario.
fn branch_only(f: &Fixture, repo: &std::path::Path, extra: &[(&str, &str)]) -> std::process::Output {
    let base = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3")]);
    f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--branch-only"], &with(&base, extra))
}

/// The head of `spec-395` on origin, empty when origin has none.
fn origin_spec_head(f: &Fixture) -> String {
    git_out(&origin_of(f, BRANCH_REPO), &["rev-parse", "--verify", "-q", "refs/heads/spec-395"])
}

fn assert_started_nothing(f: &Fixture, repo: &std::path::Path) {
    let calls = f.calls();
    assert!(!calls.lines().any(|l| l.starts_with("herdr ") || l.starts_with("gh issue edit")), "started or claimed something:\n{calls}");
    assert!(!repo.join(".claude/worktrees/spec-395").exists(), "a worktree was made");
    assert_eq!(git_out(repo, &["branch", "--list", "spec-395"]), "", "a local branch was made");
}

/// A `--branch-only` run that must refuse, naming `want`, leaving origin with
/// no spec-395.
fn branch_only_refuses(extra: &[(&str, &str)], want: &str) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let out = branch_only(&f, &repo, extra);
    let text = out_text(&out);
    assert!(!out.status.success() && text.contains(want), "{want}: {text}");
    assert!(!text.contains("integration branch:"), "a refusal reads as success: {text}");
    assert_eq!(origin_spec_head(&f), "");
    assert_started_nothing(&f, &repo);
}
