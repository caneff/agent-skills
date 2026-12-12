//! Contract tests for the `implement-dispatch` binary, against a scratch
//! origin/clone and the fake `gh`/`herdr` from `lane-fake`.

mod support;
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

#[test]
fn refuses_when_no_herdr_server_is_running() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_RUNNING", "false")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "herdr server"), "{}", out_text(&out));
}

#[test]
fn refuses_when_claude_onboarding_is_not_complete() {
    let f = Fixture::new();
    f.reset_home(false);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "onboarding"), "{}", out_text(&out));
}

#[test]
fn refuses_a_closed_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_STATE", "CLOSED")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "not an open issue"), "{}", out_text(&out));
}

#[test]
fn refuses_a_missing_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_STATE", "")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "not an open issue"), "{}", out_text(&out));
}

#[test]
fn refuses_an_origin_that_names_no_github_owner_name() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("notgithub", "main");
    std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "remote", "set-url", "origin", "/elsewhere/notgithub.git"])
        .status()
        .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "owner/name"), "{}", out_text(&out));
    assert!(!f.calls().lines().any(|l| l.starts_with("gh ")), "gh was called without an owner/name: {}", f.calls());
}

#[test]
fn a_git_failure_on_the_repo_is_reported_with_gits_own_words_1254() {
    // Any non-zero `git worktree list` must not print "not a git repo": that
    // would hide a dubious-ownership or corrupt-repo failure behind it.
    let f = Fixture::new();
    f.reset_home(true);
    let not_repo = f.mkfixture("plain", "main").parent().unwrap().join("outside-any-repo");
    std::fs::create_dir_all(&not_repo).unwrap();
    let out = f.dispatch(&["--repo", not_repo.to_str().unwrap(), "395"], &default_scenario());
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("worktree list --porcelain failed"), "{text}");
    assert!(text.to_lowercase().contains("not a git repository"), "git's own words are missing: {text}");
}

#[test]
fn refuses_when_flock_is_not_on_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // A PATH with the fake dir and every real tool except flock.
    let noflock = f.tmp.path().join("noflock");
    std::fs::create_dir_all(&noflock).unwrap();
    for t in ["git"] {
        let p = which(t);
        std::os::unix::fs::symlink(p, noflock.join(t)).unwrap();
    }
    std::os::unix::fs::symlink(support::bin_path(), f.tmp.path().join("bin/implement-dispatch-noop")).ok();
    let out = std::process::Command::new(support::bin_path())
        .args(["--repo", repo.to_str().unwrap(), "395"])
        .env_clear()
        .env("PATH", format!("{}:{}", noflock.display(), f.tmp.path().join("bin").display()))
        .env("HOME", f.home())
        .env("CALL_LOG", f.call_log())
        .envs(default_scenario())
        .output()
        .unwrap();
    assert!(refused(&out, &f.calls(), &repo, "395", "flock is not on path"), "{}", out_text(&out));
}

fn which(name: &str) -> std::path::PathBuf {
    let path = std::env::var("PATH").unwrap();
    std::env::split_paths(&path).map(|d| d.join(name)).find(|p| p.is_file()).unwrap()
}

#[test]
fn refuses_an_issue_not_labelled_ready_for_agent() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "bug")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "ready-for-agent"), "{}", out_text(&out));
}

#[test]
fn refuses_a_ready_for_agent_issue_that_is_also_held() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-agent,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "in-progress"), "{}", out_text(&out));
}

#[test]
fn refuses_when_herdr_agent_name_is_already_taken() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_AGENT_TAKEN", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(
        refused(&out, &f.calls(), &repo, "395", "sudokumaker-custom-constrain-395"),
        "{}",
        out_text(&out)
    );
}

#[test]
fn refuses_when_the_workspace_path_exists() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::create_dir_all(repo.join(".claude/worktrees/implement-395")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "already exists"), "{}", out_text(&out));
}

#[test]
fn refuses_when_git_still_registers_a_worktree_at_the_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "worktree", "add", "-q", "--detach", ".claude/worktrees/implement-394", "main"])
        .status()
        .unwrap();
    std::fs::remove_dir_all(repo.join(".claude/worktrees/implement-394")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "394"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "394", "already exists"), "{}", out_text(&out));
}

#[test]
fn refuses_when_the_branch_exists() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::process::Command::new("git").args(["-C", repo.to_str().unwrap(), "branch", "implement-396", "main"]).status().unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(!out.status.success());
    assert!(out_text(&out).contains("already exists"), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-396").exists());
    assert!(!f.calls().contains("worktree open") && !f.calls().contains("issue edit"));
}

#[test]
fn creates_the_workspace_and_branch_off_origin_default_with_no_origin_head() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let head_ref = std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "symbolic-ref", "-q", "refs/remotes/origin/HEAD"])
        .output()
        .unwrap();
    assert!(!head_ref.status.success(), "fixture unexpectedly has origin/HEAD");

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    let branch = String::from_utf8(
        std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "branch", "--show-current"]).output().unwrap().stdout,
    )
    .unwrap();
    assert_eq!(branch.trim(), "implement-395");
    let wt_head =
        String::from_utf8(std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "rev-parse", "HEAD"]).output().unwrap().stdout).unwrap();
    let origin_main = String::from_utf8(
        std::process::Command::new("git").args(["-C", repo.to_str().unwrap(), "rev-parse", "origin/main"]).output().unwrap().stdout,
    )
    .unwrap();
    assert_eq!(wt_head, origin_main);
}

#[test]
fn dispatch_keeps_its_worktree_out_of_git_status_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "", "fixture is not clean");
    std::fs::create_dir_all(repo.join(".claude/worktrees/probe")).unwrap();
    std::fs::write(repo.join(".claude/worktrees/probe/f"), "x").unwrap();
    assert!(git_out(&repo, &["status", "--porcelain"]).contains(".claude"), "fixture already ignores the path");
    std::fs::remove_dir_all(repo.join(".claude")).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "", "the workspace shows in git status");
    let exclude = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap();
    assert_eq!(exclude.lines().filter(|l| *l == "/.claude/worktrees/").count(), 1, "exclude: {exclude}");
}

#[test]
fn dispatch_leaves_the_exclude_alone_when_the_path_is_already_ignored_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let git = |a: &[&str]| {
        assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(a).status().unwrap().success());
    };
    std::fs::write(repo.join(".gitignore"), ".claude/\n").unwrap();
    git(&["add", ".gitignore"]);
    git(&["commit", "-qm", "ignore"]);
    let before = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap_or_default();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let after = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap_or_default();
    assert_eq!(before, after);
}

#[test]
fn dispatch_refuses_twice_when_a_gitignore_negation_defeats_the_exclude_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::write(repo.join(".gitignore"), "!/.claude/worktrees/\n").unwrap();
    let r = repo.to_str().unwrap();
    for n in ["395", "396"] {
        let out = f.dispatch(&["--repo", r, n], &default_scenario());
        assert!(!out.status.success(), "dispatch #{n} went ahead: {}", out_text(&out));
        assert!(out_text(&out).contains("still does not ignore"), "{}", out_text(&out));
        assert!(!repo.join(format!(".claude/worktrees/implement-{n}")).exists());
    }
    let exclude = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap();
    assert_eq!(exclude.lines().filter(|l| *l == "/.claude/worktrees/").count(), 1, "exclude: {exclude}");
}

#[test]
fn dispatch_excludes_a_symlinked_claude_dir_from_git_status_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let real_claude = repo.parent().unwrap().join("real-claude");
    std::fs::create_dir_all(real_claude.join("worktrees")).unwrap();
    std::os::unix::fs::symlink(&real_claude, repo.join(".claude")).unwrap();
    assert!(git_out(&repo, &["status", "--porcelain"]).contains(".claude"), "precondition: the symlink shows");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "415"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "");
}

#[test]
fn writes_the_trust_key_for_exactly_the_new_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let raw = std::fs::read_to_string(f.home().join(".claude.json")).unwrap();
    let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
    let projects = v.get("projects").unwrap().as_object().unwrap();
    let mut keys: Vec<&str> = projects.keys().map(String::as_str).collect();
    keys.sort();
    let mut expected = vec!["/elsewhere", wt.to_str().unwrap()];
    expected.sort();
    assert_eq!(keys, expected);
    assert_eq!(projects[wt.to_str().unwrap()]["hasTrustDialogAccepted"], true);
    assert_eq!(projects["/elsewhere"]["hasTrustDialogAccepted"], false);
    assert_eq!(v["hasCompletedOnboarding"], true);
}

#[test]
fn calls_open_start_prompt_in_order_with_the_truncated_agent_name() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let calls = f.calls();
    let herdr_calls: Vec<&str> = calls
        .lines()
        .filter(|l| l.starts_with("herdr worktree open") || l.starts_with("herdr agent start") || l.starts_with("herdr agent prompt") || l.starts_with("herdr agent read"))
        .collect();
    let name = "sudokumaker-custom-constrain-395";
    let expected = vec![
        format!(
            "herdr worktree open --cwd {} --path {} --label implement-395 --no-focus --trust-repository",
            repo.display(),
            wt.display()
        ),
        format!("herdr agent start {name} --kind claude --pane w7:p1 -- --model sonnet --plugin-dir {}", mods(&f)),
        format!("herdr agent prompt {name} /implement 395 --tier heavy --controller \"skills-ctl\" --wait --until working --timeout 120000"),
        format!("herdr agent read {name} --source visible --lines 200"),
    ];
    assert_eq!(herdr_calls, expected, "herdr calls wrong:\n{herdr_calls:?}");
}

#[test]
fn every_gh_call_names_the_repo_from_origin_and_claims_the_ticket() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    for line in calls.lines().filter(|l| l.starts_with("gh ")) {
        // `gh api` names the repo in its path, not a `--repo` flag.
        assert!(
            line.contains("--repo caneff/sudokumaker-custom-constraints") || line.starts_with("gh api --paginate repos/caneff/sudokumaker-custom-constraints/"),
            "a gh call relied on the cwd: {line}"
        );
    }
    assert!(
        calls.contains("gh issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress --add-assignee @me"),
        "ticket not claimed: {calls}"
    );
}

#[test]
fn the_report_names_path_branch_agent_and_the_cleanup_line() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let text = out_text(&out);
    assert!(text.contains(&format!("worktree: {}", wt.display())), "{text}");
    assert!(text.contains("branch:   implement-395"), "{text}");
    assert!(text.contains("agent:    sudokumaker-custom-constrain-395"), "{text}");
    assert!(text.contains(&format!("cd {} && merge-cleanup implement-395 --repo {}", repo.display(), repo.display())), "{text}");
}

// A lane worktree installs its own Node dependencies at creation (#1624).
#[test]
fn a_worktree_with_a_lockfile_gets_its_own_node_modules_1624() {
    let f = Fixture::new();
    f.reset_home(true);
    let log = f.stub_npm();
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.push_lockfile(&repo, "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let scenario = with(&default_scenario(), &[("NPM_LOG", log.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(wt.join("node_modules").is_dir(), "no node_modules in the worktree: {}", out_text(&out));
    let ran = std::fs::read_to_string(&log).unwrap();
    assert_eq!(ran.lines().count(), 1, "{ran}");
    assert!(ran.starts_with("npm ci in ") && ran.trim_end().ends_with("/implement-395"), "npm ran outside the worktree: {ran}");
}

#[test]
fn a_failed_node_install_fails_the_dispatch_and_names_the_rerun_command_1624() {
    let f = Fixture::new();
    f.reset_home(true);
    let log = f.stub_npm();
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.push_lockfile(&repo, "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let scenario = with(&default_scenario(), &[("NPM_LOG", log.to_str().unwrap()), ("NPM_RED", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("registry unreachable"), "npm's own tail is missing: {text}");
    assert!(text.contains(&format!("re-run: cd {} && npm ci", wt.display())), "{text}");
    assert!(text.contains("release the ticket:"), "the claim was not offered for release: {text}");
    assert!(!f.calls().contains("worktree open"), "the worker was handed a worktree with no dependencies: {}", f.calls());
}

#[test]
fn a_worktree_with_no_lockfile_attempts_no_install_1624() {
    let f = Fixture::new();
    f.reset_home(true);
    let log = f.stub_npm();
    // No shared install script at all: only the lane's own lockfile check
    // keeps a repo with none from reaching it (and failing here).
    std::fs::remove_file(f.home().join(".agents/skills/common")).unwrap();
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("NPM_LOG", log.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!log.exists(), "npm ran in a repo with no lockfile: {}", std::fs::read_to_string(&log).unwrap_or_default());
}

const AGENT_395: &str = "sudokumaker-custom-constrain-395";

/// A real, live child process — what a real Claude session's pid would be,
/// so the registry file's alive check has something real to check.
fn spawn_live() -> std::process::Child {
    std::process::Command::new("sleep").arg("30").spawn().unwrap()
}

#[test]
fn the_report_names_the_workers_claude_session_beside_the_herdr_agent() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    // herdr reports which sessionId it attached to the agent this run just
    // started; the registry file carrying that same sessionId is the
    // worker's, the way merge-cleanup already resolves occupancy.
    f.set_agents(&format!(r#"[{{"name":"{AGENT_395}","agent_session":{{"value":"sess-395"}}}}]"#));
    let mut child = spawn_live();
    let proc_start = lane::proc_info::read_stat(child.id() as i32).unwrap().start;
    std::fs::write(
        f.home().join(".claude/sessions").join(format!("{}.json", child.id())),
        format!(
            r#"{{"pid":{},"cwd":"{}","name":"implement-395-42","sessionId":"sess-395","procStart":"{proc_start}"}}"#,
            child.id(),
            wt.display()
        ),
    )
    .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let _ = child.kill();
    let _ = child.wait();
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("send to (SendMessage): implement-395-42"), "{}", out_text(&out));
}

#[test]
fn no_matching_herdr_agent_session_reports_not_registered_yet_instead_of_failing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("send to (SendMessage): not registered yet; ListAgents shows it as implement-395-…"), "{}", out_text(&out));
}

#[test]
fn a_non_worker_session_sharing_the_worktree_and_sorting_first_is_not_reported() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    f.set_agents(&format!(r#"[{{"name":"{AGENT_395}","agent_session":{{"value":"sess-worker"}}}}]"#));
    // Two live sessions share the worktree's cwd: a stray one (someone else
    // attached a session in the same workspace) and the real worker. The
    // stray one's registry file is named to sort first regardless of the
    // two real pids, the way live_in's own file-name order could otherwise
    // pick it — only the herdr-reported sessionId decides which one wins.
    let mut other = spawn_live();
    let mut worker = spawn_live();
    let other_start = lane::proc_info::read_stat(other.id() as i32).unwrap().start;
    let worker_start = lane::proc_info::read_stat(worker.id() as i32).unwrap().start;
    std::fs::write(
        f.home().join(".claude/sessions").join("0000000001.json"),
        format!(
            r#"{{"pid":{},"cwd":"{}","name":"not-the-worker","sessionId":"sess-other","procStart":"{other_start}"}}"#,
            other.id(),
            wt.display()
        ),
    )
    .unwrap();
    std::fs::write(
        f.home().join(".claude/sessions").join(format!("{}.json", worker.id())),
        format!(
            r#"{{"pid":{},"cwd":"{}","name":"implement-395-42","sessionId":"sess-worker","procStart":"{worker_start}"}}"#,
            worker.id(),
            wt.display()
        ),
    )
    .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let _ = other.kill();
    let _ = other.wait();
    let _ = worker.kill();
    let _ = worker.wait();
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        out_text(&out).contains("send to (SendMessage): implement-395-42"),
        "the non-worker session sorting first should not be reported: {}",
        out_text(&out)
    );
}

#[test]
fn a_live_matching_session_with_no_name_key_at_all_reports_not_registered_yet() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    f.set_agents(&format!(r#"[{{"name":"{AGENT_395}","agent_session":{{"value":"sess-395"}}}}]"#));
    // A live, sessionId-matching registry file with no "name" key at all —
    // real files sometimes lack it.
    let mut child = spawn_live();
    std::fs::write(
        f.home().join(".claude/sessions").join(format!("{}.json", child.id())),
        format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-395"}}"#, child.id(), wt.display()),
    )
    .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let _ = child.kill();
    let _ = child.wait();
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        out_text(&out).contains("send to (SendMessage): not registered yet; ListAgents shows it as implement-395-…"),
        "a nameless session should report the fallback, not a blank name: {}",
        out_text(&out)
    );
}

#[test]
fn model_reaches_agent_start_and_pane_falls_back_to_pane_list() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_NO_ROOT_PANE", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--model", "opus", "397"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l == format!("herdr agent start sudokumaker-custom-constrain-397 --kind claude --pane w8:p3 -- --model opus --plugin-dir {}", mods(&f))),
        "{}",
        f.calls()
    );
}

#[test]
fn refuses_a_model_other_than_sonnet_or_opus() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--model", "haiku", "398"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "398", "model"), "{}", out_text(&out));
}

#[test]
fn a_flag_with_no_value_is_refused_not_looped_on() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["398", "--model"], &default_scenario());
    assert!(!out.status.success());
    assert!(out_text(&out).contains("--model needs a value"), "{}", out_text(&out));
    let _ = repo;
}

#[test]
fn a_documentation_label_puts_tier_light_in_the_brief() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "documentation,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "403"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-403 /implement 403 --tier light --controller \"skills-ctl\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn controller_flag_overrides_the_session_registry() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "other-9", "404"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-404 /implement 404 --tier heavy --controller \"other-9\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn refuses_when_no_controller_session_is_found_and_none_is_named() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::remove_file(f.session_file()).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "405"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "405", "controller"), "{}", out_text(&out));
}

#[test]
fn skips_a_session_file_whose_procstart_is_not_the_live_process() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_session("skills-ctl", "1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "406"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "406", "controller"), "{}", out_text(&out));
}

#[test]
fn a_controller_name_with_spaces_reaches_the_brief_whole_quoted() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_session("bank drill composition", &f.own_proc_start());
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "407"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-407 /implement 407 --tier heavy --controller \"bank drill composition\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn refuses_a_controller_name_holding_a_double_quote() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "say \"hi\"", "408"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "408", "controller"), "{}", out_text(&out));
}

#[test]
fn the_base_is_origin_master_when_origin_has_no_main_and_no_head() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("masteronly", "master");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "401"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-401");
    let wt_head =
        String::from_utf8(std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "rev-parse", "HEAD"]).output().unwrap().stdout).unwrap();
    let origin_master =
        String::from_utf8(std::process::Command::new("git").args(["-C", repo.to_str().unwrap(), "rev-parse", "origin/master"]).output().unwrap().stdout)
            .unwrap();
    assert_eq!(wt_head, origin_master);
}

#[test]
fn refuses_when_the_resolved_base_is_not_on_origin() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("trunkonly", "trunk");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "402"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "402", "origin/main"), "{}", out_text(&out));
}

#[test]
fn a_stalled_prompt_that_persists_releases_the_claim_closes_the_pane_and_keeps_the_workspace() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_STALL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "399"], &scenario);
    assert!(!out.status.success());
    assert!(out_text(&out).contains("agent_prompt_stalled"), "{}", out_text(&out));
    assert!(repo.join(".claude/worktrees/implement-399").is_dir());
    let calls = f.calls();
    assert!(calls.lines().any(|l| l.starts_with("herdr agent send-keys ") && l.ends_with(" Enter")), "Enter never resent: {calls}");
    assert!(
        calls.lines().any(|l| l == format!("gh issue edit 399 --repo {SLUG} --remove-label in-progress --add-label ready-for-agent --remove-assignee @me")),
        "the claim was left on a ticket with no worker: {calls}"
    );
    assert!(calls.lines().any(|l| l.starts_with("herdr pane close ")), "the pane was left open: {calls}");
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

#[test]
fn a_failure_past_the_claim_prints_each_tickets_release_line() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = failed_workspace_add(&f, &repo, "412", &[]);
    assert!(!out.status.success());
    assert!(
        out_text(&out).contains(&format!("release the ticket: gh issue edit 412 --repo {SLUG} --remove-label in-progress --add-label ready-for-agent --remove-assignee @me")),
        "{}",
        out_text(&out)
    );
}

#[test]
fn a_failure_past_the_claim_on_a_ready_for_human_ticket_prints_a_release_that_keeps_its_label() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = failed_workspace_add(&f, &repo, "413", &[("GH_LABELS", "ready-for-human")]);
    assert!(!out.status.success());
    let text = out_text(&out);
    assert!(text.contains(&format!("release the ticket: gh issue edit 413 --repo {SLUG} --remove-label in-progress --remove-assignee @me")), "{text}");
    assert!(!text.contains("--add-label ready-for-human"), "{text}");
}

#[test]
fn a_claim_edit_that_fails_without_applying_releases_nothing_for_that_ticket() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_EDIT_FAIL", "442")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "442"], &scenario);
    assert!(!out.status.success());
    assert!(out_text(&out).contains("read back: the claim is not on"), "{}", out_text(&out));
    assert!(!f.calls().contains("--remove-label in-progress"), "released a claim that was never set: {}", f.calls());
}

#[test]
fn a_stalled_prompt_followed_by_a_successful_resend_dispatches_normally() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_STALL", "1"), ("HERDR_STALL_RESEND_OK", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "399"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(calls.lines().any(|l| l.starts_with("herdr agent send-keys ") && l.ends_with(" Enter")), "{calls}");
    assert!(!calls.contains("--remove-label in-progress"), "a dispatched worker's claim was released: {calls}");
    assert!(!calls.lines().any(|l| l.starts_with("herdr pane close ")), "{calls}");
}

#[test]
fn a_claim_edit_that_errors_after_applying_leaves_the_ticket_unclaimed() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let claims = f.tmp.path().join("claims");
    std::fs::create_dir_all(&claims).unwrap();
    let scenario = with(&default_scenario(), &[("GH_CLAIM_DIR", claims.to_str().unwrap()), ("GH_ISSUE_EDIT_APPLIED_FAIL", "441")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "441"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("could not claim #441"), "{}", out_text(&out));
    assert!(!claims.join("441").exists(), "the claim the failed edit applied is still on the ticket: {}", f.calls());
}

#[test]
fn two_concurrent_dispatches_both_leave_their_trust_keys() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo_a = f.mkfixture("race-a", "main");
    let repo_b = f.mkfixture("race-b", "main");
    // Holds each dispatch's seed-trust critical section open long enough that,
    // without the flock, both would read ~/.claude.json before either writes
    // it back — the only way this test can actually witness the lock instead
    // of passing by luck on how fast two processes happen to interleave.
    let scenario = with(&default_scenario(), &[("LANE_SEED_TRUST_DELAY_MS", "200")]);
    let (out_a, out_b) = std::thread::scope(|s| {
        let ta = s.spawn(|| f.dispatch(&["--repo", repo_a.to_str().unwrap(), "501"], &scenario));
        let tb = s.spawn(|| f.dispatch(&["--repo", repo_b.to_str().unwrap(), "502"], &scenario));
        (ta.join().unwrap(), tb.join().unwrap())
    });
    assert!(out_a.status.success(), "{}", out_text(&out_a));
    assert!(out_b.status.success(), "{}", out_text(&out_b));

    let raw = std::fs::read_to_string(f.home().join(".claude.json")).unwrap();
    let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
    let wt_a = repo_a.join(".claude/worktrees/implement-501");
    let wt_b = repo_b.join(".claude/worktrees/implement-502");
    assert_eq!(v["projects"][wt_a.to_str().unwrap()]["hasTrustDialogAccepted"], true, "{raw}");
    assert_eq!(v["projects"][wt_b.to_str().unwrap()]["hasTrustDialogAccepted"], true, "{raw}");
    assert!(v["projects"]["/elsewhere"].is_object(), "{raw}");
}

#[test]
fn the_trust_pre_seed_keeps_claude_jsons_original_permissions() {
    use std::os::unix::fs::PermissionsExt;
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let claude_json = f.home().join(".claude.json");
    std::fs::set_permissions(&claude_json, std::fs::Permissions::from_mode(0o600)).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let mode = std::fs::metadata(&claude_json).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600, "the rewrite widened ~/.claude.json's permissions");
}

#[test]
fn an_empty_controller_flag_falls_back_to_the_session_registry() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "", "409"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-409 /implement 409 --tier heavy --controller \"skills-ctl\" --wait --until working --timeout 120000"),
        "an empty --controller should fall back to the session name, not dispatch with an empty one: {}",
        f.calls()
    );
}

#[test]
fn a_reader_that_closes_early_gets_a_clean_nonzero_exit_no_panic_text() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let (code, stderr) = f.dispatch_broken_pipe(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert_eq!(code, Some(lane::io_safe::BROKEN_PIPE_EXIT), "stderr: {stderr}");
    assert!(!stderr.contains("panicked"), "{stderr}");
    assert!(!stderr.contains("Broken pipe"), "{stderr}");
}

#[test]
fn spec_mode_briefs_implement_spec_in_a_spec_workspace() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/spec-395");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));

    let branch = String::from_utf8(
        std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "branch", "--show-current"]).output().unwrap().stdout,
    )
    .unwrap();
    assert_eq!(branch.trim(), "spec-395");
    let calls = f.calls();
    let herdr_calls: Vec<&str> = calls
        .lines()
        .filter(|l| l.starts_with("herdr worktree open") || l.starts_with("herdr agent start") || l.starts_with("herdr agent prompt"))
        .collect();
    // 32 chars exactly: the repo part is cut to make room for "-spec-395".
    let name = "sudokumaker-custom-cons-spec-395";
    assert_eq!(name.len(), 32);
    let expected = vec![
        format!("herdr worktree open --cwd {} --path {} --label spec-395 --no-focus --trust-repository", repo.display(), wt.display()),
        format!("herdr agent start {name} --kind claude --pane w7:p1 -- --model opus --plugin-dir {}", mods(&f)),
        format!("herdr agent prompt {name} /implement-spec 395 --slots 3 --controller \"skills-ctl\" --wait --until working --timeout 120000"),
    ];
    assert_eq!(herdr_calls, expected, "herdr calls wrong:\n{herdr_calls:?}");
    assert!(
        calls.contains("gh issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress --add-assignee @me"),
        "ticket not claimed: {calls}"
    );
    assert!(out_text(&out).contains("merge-cleanup spec-395"), "{}", out_text(&out));
    assert!(out_text(&out).contains("dispatched #395 (opus, spec, 3 slots, controller skills-ctl)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_without_slots_defaults_to_five_in_the_brief() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("/implement-spec 395 --slots 5 --controller"), "{}", f.calls());
    assert!(out_text(&out).contains("spec, 5 slots"), "{}", out_text(&out));
}

#[test]
fn slots_without_spec_mode_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--slots", "3", "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "--slots"), "{}", out_text(&out));
}

#[test]
fn slots_that_is_not_a_positive_integer_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    for bad in ["three", "0", "-1", ""] {
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", bad], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "--slots"), "--slots {bad:?}: {}", out_text(&out));
    }
}

#[test]
fn spec_mode_refuses_an_issue_without_the_spec_label() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "not labelled spec"), "{}", out_text(&out));
}

#[test]
fn plain_mode_refuses_a_spec_labelled_issue_naming_spec_mode() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "--spec"), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
}

#[test]
fn spec_mode_still_refuses_a_held_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "in-progress"), "{}", out_text(&out));
}

#[test]
fn help_documents_both_modes() {
    let f = Fixture::new();
    let out = f.dispatch(&["--help"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let text = out_text(&out);
    for want in [
        "--clump <issue number> <issue number>...",
        "/implement <n>... --tier",
        "--spec <n> [--slots <k>]",
        "/implement-spec <n> --slots <k>",
        "spec-<n>",
        "ready-for-human",
        "--chris-merges",
        "Several issue numbers are one clump",
        "They need --clump",
        "A ticket with an open blocker is refused",
        "the pane is read back",
        "Spec mode refuses when 8 or more spec runs are live",
        "Every mode refuses when 28 implement sessions are live",
        "- **Dispatch cap**",
        "--await-slot",
        "a clump is always heavy",
        "for the lowest number named",
        "Integration branch: a spec with more than one slice",
        "git config branch.implement-<n>.base reads spec-<p>",
        "--subagent --run <run-id>",
        "Subagent mode (--subagent)",
    ] {
        assert!(text.contains(want), "help lacks {want:?}:\n{text}");
    }
}

#[test]
fn a_ready_for_human_ticket_is_claimed_and_briefed_as_chris_merges() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "enhancement,ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "410"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(
        calls.lines().any(|l| l
            == "gh issue edit 410 --repo caneff/sudokumaker-custom-constraints --add-label in-progress --add-assignee @me"),
        "ready-for-human ticket not claimed with ready-for-human kept: {calls}"
    );
    assert!(
        !calls.lines().any(|l| l.contains("--remove-label ready-for-human")),
        "claim removed ready-for-human, but it must survive the build as the Chris-merges signal: {calls}"
    );
    assert!(
        calls.lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-410 /implement 410 --tier heavy --controller \"skills-ctl\" --chris-merges --wait --until working --timeout 120000"),
        "{calls}"
    );
    assert!(out_text(&out).contains("dispatched #410 (sonnet, heavy tier, Chris merges, controller skills-ctl)"), "{}", out_text(&out));
}

#[test]
fn a_failure_past_the_claim_on_a_ready_for_human_ticket_only_undoes_in_progress() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // A persistent stall releases the claim itself, and that release is the
    // same edit the printed release line is.
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-human"), ("HERDR_STALL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "411"], &scenario);
    assert!(!out.status.success());
    let calls = f.calls();
    assert!(
        calls.lines().any(|l| l == "gh issue edit 411 --repo caneff/sudokumaker-custom-constraints --remove-label in-progress --remove-assignee @me"),
        "{calls}"
    );
    assert!(!calls.contains("--add-label ready-for-human"), "release re-added ready-for-human, but the claim never removed it: {calls}");
}

#[test]
fn a_claimed_ready_for_human_ticket_still_refuses_a_second_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // What the ticket looks like mid-build: ready-for-human kept, in-progress added.
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-human,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "414"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "414", "in-progress"), "{}", out_text(&out));
}

#[test]
fn refuses_an_issue_labelled_both_ready_for_agent_and_ready_for_human() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-agent,ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "412"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "412", "both"), "{}", out_text(&out));
}

#[test]
fn spec_mode_refuses_a_ready_for_human_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "413", "--slots", "2"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "413", "ready-for-human"), "{}", out_text(&out));
}

#[test]
fn spec_mode_briefs_the_parsed_slot_count_and_honours_model() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "007", "--model", "sonnet"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    let name = "sudokumaker-custom-cons-spec-395";
    assert!(calls.lines().any(|l| l == format!("herdr agent start {name} --kind claude --pane w7:p1 -- --model sonnet --plugin-dir {}", mods(&f))), "{calls}");
    assert!(
        calls.lines().any(|l| l
            == format!("herdr agent prompt {name} /implement-spec 395 --slots 7 --controller \"skills-ctl\" --wait --until working --timeout 120000")),
        "{calls}"
    );
}

const SLUG: &str = "caneff/sudokumaker-custom-constraints";

fn claim_line(n: &str) -> String {
    format!("gh issue edit {n} --repo {SLUG} --remove-label ready-for-agent --add-label in-progress --add-assignee @me")
}

#[test]
fn a_clump_claims_every_ticket_and_names_one_workspace_for_the_lowest() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Named out of order on purpose: the lowest names the workspace, not
    // the first one typed.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "421", "420", "422"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    for n in ["420", "421", "422"] {
        assert!(calls.lines().any(|l| l == claim_line(n)), "#{n} was not claimed: {calls}");
    }
    assert_eq!(calls.lines().filter(|l| l.starts_with("herdr worktree open")).count(), 1, "one workspace only: {calls}");
    assert!(calls.contains("--label implement-420"), "{calls}");
    assert!(repo.join(".claude/worktrees/implement-420").is_dir(), "{calls}");
    assert!(!repo.join(".claude/worktrees/implement-421").exists(), "{calls}");
    assert!(out_text(&out).contains("dispatched #420 #421 #422 (sonnet, heavy tier, controller skills-ctl)"), "{}", out_text(&out));
    assert!(out_text(&out).contains("branch:   implement-420"), "{}", out_text(&out));
}

#[test]
fn a_clumps_brief_carries_every_ticket_in_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "424", "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let prefix = "herdr agent prompt sudokumaker-custom-constrain-423 /implement 423 424 --tier heavy --controller \"skills-ctl\"";
    let tail = " --wait --until working --timeout 120000";
    assert!(f.calls().lines().any(|l| l.starts_with(prefix) && l.ends_with(tail)), "{}", f.calls());
}

fn prompt_line(f: &Fixture) -> String {
    f.calls().lines().find(|l| l.starts_with("herdr agent prompt")).unwrap_or_default().to_string()
}

#[test]
fn a_clumps_brief_says_internal_blockers_are_ignored_shas_do_not_survive_a_squash_and_the_report_is_one() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "424", "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let line = prompt_line(&f);
    for needle in [
        "a blocker that is another ticket of this clump is ignored",
        "per-ticket shas do not survive the squash merge",
        "the PR-up report is one report for the clump, not one per ticket",
    ] {
        assert!(line.contains(needle), "clump brief lacks {needle:?}: {line}");
    }
}

#[test]
fn a_single_tickets_brief_carries_no_clump_note() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let line = prompt_line(&f);
    // Equality, not absence: an empty line (no prompt sent) must not pass.
    assert_eq!(
        line,
        "herdr agent prompt sudokumaker-custom-constrain-423 /implement 423 --tier heavy --controller \"skills-ctl\" --wait --until working --timeout 120000"
    );
}

#[test]
fn a_clump_holding_one_unclaimable_ticket_claims_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_427", "OPEN\tready-for-agent,in-progress\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "425", "426", "427"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "425", "#427 is labelled in-progress"), "{}", out_text(&out));
}

#[test]
fn a_claim_that_fails_partway_releases_the_tickets_already_claimed() {
    // The claim is one gh call per ticket, so "no partial claim" cannot be a
    // pre-check alone: a call that fails after its siblings succeeded has to
    // put them back.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_EDIT_FAIL", "430")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "428", "429", "430"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("could not claim #430"), "{}", out_text(&out));
    let calls = f.calls();
    for n in ["428", "429"] {
        assert!(
            calls.lines().any(|l| l
                == format!("gh issue edit {n} --repo {SLUG} --remove-label in-progress --add-label ready-for-agent --remove-assignee @me")),
            "#{n} was claimed and never released: {calls}"
        );
    }
    assert!(!calls.contains("worktree open"), "{calls}");
    assert!(!repo.join(".claude/worktrees/implement-428").exists(), "{calls}");
}

#[test]
fn a_clump_is_always_heavy_even_when_every_ticket_is_documentation() {
    // Light tier lands straight on the default branch with no PR, and the
    // merged PR's closingIssuesReferences is the only record merge-cleanup
    // can clear a clump's claims from — so a light clump would land with
    // every ticket but the branch's own still claimed.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let docs = "OPEN\tdocumentation,ready-for-agent\t";
    let all_docs = with(&default_scenario(), &[("GH_ISSUE_431", docs), ("GH_ISSUE_432", docs)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "431", "432"], &all_docs);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("/implement 431 432 --tier heavy"), "{}", f.calls());
    assert!(!f.calls().contains("--tier light"), "{}", f.calls());

    // One documentation ticket is unchanged: still light.
    let f2 = Fixture::new();
    f2.reset_home(true);
    let repo2 = f2.mkfixture("sudokumaker-custom-constraints", "main");
    let one = with(&default_scenario(), &[("GH_ISSUE_433", docs)]);
    let out2 = f2.dispatch(&["--repo", repo2.to_str().unwrap(), "433"], &one);
    assert!(out2.status.success(), "{}", out_text(&out2));
    assert!(f2.calls().contains("/implement 433 --tier light"), "{}", f2.calls());
}

#[test]
fn a_clump_holding_a_ready_for_human_ticket_is_briefed_chris_merges() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_436", "OPEN\tenhancement,ready-for-human\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "435", "436"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(calls.lines().any(|l| l == claim_line("435")), "{calls}");
    assert!(
        calls.lines().any(|l| l == format!("gh issue edit 436 --repo {SLUG} --add-label in-progress --add-assignee @me")),
        "ready-for-human must survive the claim: {calls}"
    );
    assert!(calls.contains("/implement 435 436 --tier heavy --controller \"skills-ctl\" --chris-merges"), "{calls}");
    assert!(out_text(&out).contains("dispatched #435 #436 (sonnet, heavy tier, Chris merges, controller skills-ctl)"), "{}", out_text(&out));
}

#[test]
fn the_same_ticket_named_twice_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "437", "437"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "437", "#437 is named twice"), "{}", out_text(&out));
}

#[test]
fn a_leading_zero_does_not_make_a_second_ticket() {
    // An issue number is the number: `007` and `7` are one ticket. Compared
    // as text they are two, and the clump would claim and brief the same
    // issue twice while `0437` named the branch.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "0437", "437"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "437", "#437 is named twice"), "{}", out_text(&out));

    let f2 = Fixture::new();
    f2.reset_home(true);
    let repo2 = f2.mkfixture("sudokumaker-custom-constraints", "main");
    let out2 = f2.dispatch(&["--repo", repo2.to_str().unwrap(), "0438"], &default_scenario());
    assert!(out2.status.success(), "{}", out_text(&out2));
    assert!(f2.calls().contains("/implement 438 --tier"), "{}", f2.calls());
    assert!(repo2.join(".claude/worktrees/implement-438").is_dir(), "{}", f2.calls());
}

#[test]
fn spec_mode_still_takes_one_ticket_only() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "438", "--slots", "2", "439"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "438", "one ticket at a time"), "{}", out_text(&out));
}

fn claim_lock(f: &Fixture) -> std::path::PathBuf {
    f.home().join(".implement-dispatch-claim-caneff__claimrace.lock")
}

fn claim_edits(calls: &str, n: &str) -> usize {
    calls.lines().filter(|l| l.starts_with(&format!("gh issue edit {n} ")) && l.contains("--add-label in-progress")).count()
}

#[test]
fn two_overlapping_dispatches_of_one_ticket_claim_it_once() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("claimrace", "main");
    let claims = f.home().join("claims");
    std::fs::create_dir_all(&claims).unwrap();
    // Both dispatches must reach the reread immediately before the claim
    // edit together, before either can edit: a barrier at the fake gh's
    // second `issue view` of the ticket, independent of the lock — that
    // reread is the actual critical section the lock protects. With the
    // lock, the second run cannot reach its reread until the first finishes
    // claiming, so the barrier times out and it reads the claim; without
    // it, both reach the reread free and both claim.
    let barrier = f.home().join("barrier");
    std::fs::create_dir_all(&barrier).unwrap();
    let scenario = with(&default_scenario(), &[("GH_VIEW_BARRIER_DIR", barrier.to_str().unwrap()), ("GH_CLAIM_DIR", claims.to_str().unwrap())]);
    let (a, b) = std::thread::scope(|s| {
        let ta = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "601"], &scenario));
        let tb = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "601"], &scenario));
        (ta.join().unwrap(), tb.join().unwrap())
    });
    let ok = [&a, &b].iter().filter(|o| o.status.success()).count();
    assert_eq!(ok, 1, "{}\n---\n{}", out_text(&a), out_text(&b));
    assert_eq!(claim_edits(&f.calls(), "601"), 1, "{}", f.calls());
    let loser = if a.status.success() { &b } else { &a };
    assert!(out_text(loser).contains("#601 is labelled in-progress"), "{}", out_text(loser));
}

#[test]
fn a_held_claim_lock_refuses_naming_the_holder_and_claims_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("claimrace", "main");
    let lock = claim_lock(&f);
    std::fs::write(&lock, "pid 4242 claiming #601\n").unwrap();
    let mut holder = std::process::Command::new("flock").arg(&lock).args(["sleep", "5"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    let scenario = with(&default_scenario(), &[("LANE_CLAIM_LOCK_WAIT_MS", "200")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "601"], &scenario);
    let _ = holder.kill();
    let _ = holder.wait();
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("pid 4242 claiming #601"), "{}", out_text(&out));
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn an_abandoned_claim_lock_file_does_not_wedge_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("claimrace", "main");
    // Content from a dead run, no flock held on it.
    std::fs::write(claim_lock(&f), "pid 999999 claiming #601\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "601"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_ticket_claimed_between_the_read_and_the_edit_is_refused_and_never_released() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("claimrace", "main");
    let claims = f.home().join("claims");
    std::fs::create_dir_all(&claims).unwrap();
    // Ticket 602 is claimed by someone else after the refusal pass read it
    // free: the fake hides the claim from the first view of it only.
    std::fs::write(claims.join("602"), "").unwrap();
    let scenario = with(
        &default_scenario(),
        &[("GH_CLAIM_DIR", claims.to_str().unwrap()), ("GH_ISSUE_602", "OPEN\tenhancement,ready-for-agent\t"), ("GH_CLAIM_HIDE_UNTIL_EDIT", "602")],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "601", "602"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert_eq!(claim_edits(&calls, "602"), 0, "{calls}");
    assert!(!calls.contains("gh issue edit 602 "), "released a ticket this run never claimed: {calls}");
}

#[test]
fn a_dispatch_writes_its_pid_and_tickets_into_the_claim_lock_note() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("claimrace", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "601"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let note = std::fs::read_to_string(claim_lock(&f)).unwrap();
    assert!(note.starts_with("pid ") && note.contains("claiming #601"), "{note}");
}

#[test]
fn a_held_claim_lock_with_no_note_says_so() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("claimrace", "main");
    let lock = claim_lock(&f);
    std::fs::write(&lock, "").unwrap();
    let mut holder = std::process::Command::new("flock").arg(&lock).args(["sleep", "5"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    let scenario = with(&default_scenario(), &[("LANE_CLAIM_LOCK_WAIT_MS", "200")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "601"], &scenario);
    let _ = holder.kill();
    let _ = holder.wait();
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("holder's note not written"), "{}", out_text(&out));
}

fn hooks_dir(repo: &std::path::Path) -> std::path::PathBuf {
    repo.join(".git/hooks")
}

#[test]
fn dispatch_installs_the_identity_guard_and_a_worktree_commit_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    git(&["add", "g"]);
    let bad = git(&["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(!bad.status.success(), "a foreign email committed: {}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "refusal did not name itself: {}", out_text(&bad));
    let good = git(&["commit", "-qm", "x"]);
    assert!(good.status.success(), "configured identity refused: {}", out_text(&good));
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

/// A relative `core.hooksPath` resolves per worktree, so the guard the
/// dispatch installs under the primary checkout is not what the worker's
/// commits run (#2421).
#[test]
fn a_worktree_whose_hooks_are_not_the_guard_gets_no_worker() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".githooks"), &repo);

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());

    let text = out_text(&out);
    assert!(!out.status.success(), "a worker started without the guard: {text}");
    let slot = repo.join(".claude/worktrees/implement-395/.githooks/pre-commit");
    assert!(text.contains(&format!("{} cannot be read", slot.display())), "{text}");
    assert!(text.contains("core.hooksPath is relative (.githooks)"), "{text}");
    assert!(!f.calls().contains("agent start"), "{}", f.calls());
}

#[test]
fn a_hooks_path_that_cannot_be_created_is_reported_with_the_unset_command() {
    // /proc takes no new directories, the way /home/agent/... failed on this box.
    let (repo, bad, text) = dispatch_on_a_bad_hooks_path(|_, repo| {
        let p = std::path::PathBuf::from("/proc/lane-1327-no-hooks");
        set_local_hooks_path(&p, repo);
        p
    });
    assert!(text.contains("cannot use /proc/lane-1327-no-hooks as the hooks dir"), "{text}");
    assert_names_the_hooks_path(&bad, "local", &format!("git -C '{}' config --unset core.hooksPath", repo.display()), &text);
}

#[test]
fn a_hooks_path_git_cannot_resolve_is_reported_with_the_unset_command() {
    let (repo, bad, text) = dispatch_on_a_bad_hooks_path(|_, repo| {
        let blocker = repo.join("not-a-dir");
        std::fs::write(&blocker, "x").unwrap();
        let p = blocker.join("hooks");
        set_local_hooks_path(&p, repo);
        p
    });
    assert!(text.contains("cannot resolve the hooks dir"), "{text}");
    assert_names_the_hooks_path(&bad, "local", &format!("git -C '{}' config --unset core.hooksPath", repo.display()), &text);
}

/// The ticket's own failure: the dir exists and this user cannot write it.
/// `/proc/sys` takes no new files, so `create_dir_all` succeeds and only the
/// write probe refuses.
#[test]
fn an_existing_unwritable_hooks_path_is_reported_with_the_unset_command() {
    let (repo, bad, text) = dispatch_on_a_bad_hooks_path(|_, repo| {
        let p = std::path::PathBuf::from("/proc/sys");
        set_local_hooks_path(&p, repo);
        p
    });
    assert!(text.contains("cannot use /proc/sys as the hooks dir"), "{text}");
    assert!(!text.contains("cannot install"), "{text}");
    assert_names_the_hooks_path(&bad, "local", &format!("git -C '{}' config --unset core.hooksPath", repo.display()), &text);
}

/// The ticket never found where the bad value came from; a global one is as
/// likely as a local one, and its unset command is a different line.
#[test]
fn a_global_hooks_path_is_reported_with_the_global_unset_command() {
    let (_, bad, text) = dispatch_on_a_bad_hooks_path(|f, _| {
        let p = std::path::PathBuf::from("/proc/lane-1327-no-hooks");
        git_config(&["--file".as_ref(), f.home().join(".gitconfig").as_os_str(), "core.hooksPath".as_ref(), p.as_os_str()]);
        p
    });
    assert_names_the_hooks_path(&bad, "global", "git config --global --unset core.hooksPath", &text);
}

/// A repo already carrying *this build's own* pre-commit wrapper from an
/// earlier dispatch must be recognised as already-installed, byte-identity,
/// and not displaced (its bytes stay stable; it is still rewritten in place
/// so a lost executable bit is repaired, #1054). The hazard this guards (review finding C2 on #1006's own
/// diff, reproduced as a fork bomb): the pre-commit wrapper's own body
/// hard-codes the name it displaces a foreign hook to (`pre-commit.foreign`)
/// — so if a code change ever alters the wrapper's bytes without changing
/// what it actually needs to (here: an earlier draft added `"$@"` to the
/// guard's `exec` line, which pre-commit never uses), every already-
/// dispatched repo's own wrapper reads as "foreign" on the next dispatch,
/// gets displaced to `pre-commit.foreign`, and that displaced copy's body —
/// unaware it is not `pre-commit` any more — still checks for and calls
/// `pre-commit.foreign`, i.e. itself: self-reference, then recursion, then a
/// forked process for every commit.
#[test]
fn a_repo_already_carrying_this_builds_own_pre_commit_wrapper_is_not_displaced_on_redispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let current_wrapper = "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\nif [ -e \"$dir/pre-commit.foreign\" ]; then\n  \"$dir/pre-commit.foreign\" \"$@\" || exit $?\nfi\nexec \"$dir/commit-identity-guard\"\n";
    std::fs::write(&hook, current_wrapper).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    assert_eq!(
        std::fs::read_to_string(&hook).unwrap(),
        current_wrapper,
        "an already-installed wrapper changed bytes instead of being recognised as ours — its bytes must stay stable across a dispatch that changes nothing pre-commit cares about"
    );
    let foreign_slot = hooks_dir(&repo).join("pre-commit.foreign");
    assert!(
        !foreign_slot.exists(),
        "a wrapper this build itself installs was displaced to pre-commit.foreign — the self-recursion hazard (#1006 C2)"
    );
    refuses_a_foreign_email_commit(&repo, "395");
}

/// A wrapper whose bytes still match but whose executable bit was cleared
/// after install: git silently ignores a non-executable hook, so a
/// byte-identical wrapper must still be repaired on the next dispatch, not
/// taken as "already ours" and left inert.
#[test]
fn a_byte_identical_wrapper_that_lost_its_executable_bit_is_repaired_on_redispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    for slot in ["pre-commit", "pre-push"] {
        let hook = hooks_dir(&repo).join(slot);
        std::fs::set_permissions(&hook, std::os::unix::fs::PermissionsExt::from_mode(0o644)).unwrap();
    }

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    for slot in ["pre-commit", "pre-push"] {
        let mode = std::os::unix::fs::PermissionsExt::mode(&std::fs::metadata(hooks_dir(&repo).join(slot)).unwrap().permissions());
        assert!(mode & 0o111 != 0, "{slot} left non-executable (mode {mode:o}) by a redispatch");
    }
    refuses_a_foreign_email_commit(&repo, "396");
}

/// A reworded comment changes the pre-push wrapper's bytes in every repo
/// already dispatched. Displacing that old copy to `pre-push.foreign` would
/// make it run `pre-push.foreign`, itself, on every push; the code is the
/// lane's own, so the install replaces it in place.
#[test]
fn a_pre_push_wrapper_differing_only_in_its_comment_is_replaced_not_displaced() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let hook = hooks_dir(&repo).join("pre-push");
    let current = std::fs::read_to_string(&hook).unwrap();
    let mut lines: Vec<&str> = current.split('\n').collect();
    lines[1] = "# lane commit-identity guard wrapper (#934, worded as an earlier build had it)";
    std::fs::write(&hook, lines.join("\n")).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!hooks_dir(&repo).join("pre-push.foreign").exists(), "the lane's own earlier wrapper was displaced onto itself");
    assert_eq!(std::fs::read_to_string(&hook).unwrap(), current, "the earlier wrapper was not replaced with this build's");
}

/// The pre-commit guard never fires on a replayed commit: a cherry-pick or
/// rebase can rewrite a commit's email with exit 0. This is the end-to-end
/// proof that the pre-push half installed alongside it catches what
/// pre-commit cannot: cherry-pick a commit under a foreign committer email
/// (never touching `git commit` at all), then push it.
#[test]
fn dispatch_installs_the_pre_push_guard_and_a_replayed_foreign_email_commit_is_refused_at_push() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();

    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    assert!(git(&["commit", "-qm", "x"]).status.success());
    let sha = String::from_utf8(git(&["rev-parse", "HEAD"]).stdout).unwrap().trim().to_string();

    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    let cp = git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]);
    assert!(cp.status.success(), "cherry-pick itself failed: {}", out_text(&cp));
    assert!(
        !String::from_utf8_lossy(&cp.stderr).contains("commit-identity guard"),
        "pre-commit ran on a cherry-pick, invalidating this test's premise: {}",
        out_text(&cp)
    );

    let bad = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(!bad.status.success(), "a replayed foreign-email commit was pushed: {}", out_text(&bad));
    assert!(
        String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard (pre-push)"),
        "refusal did not name itself: {}",
        out_text(&bad)
    );

    assert!(git(&["commit", "-q", "--amend", "--reset-author", "--no-edit"]).status.success());
    let good = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(good.status.success(), "the fixed-up identity was still refused: {}", out_text(&good));
}

/// The buffered wrapper's `mktemp` file must not leak: `exec`ing the guard as
/// the wrapper's last step would replace the shell image and skip the `trap
/// ... EXIT` cleaning the buffer up, so every successful push would leave
/// one file behind in `$TMPDIR`. Runs several pushes through a `$TMPDIR` of
/// its own and asserts it holds no stray files once they're done.
#[test]
fn a_successful_push_leaves_no_stray_stdin_buffer_file_behind() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let scratch_tmpdir = f.tmp.path().join("push-tmpdir");
    std::fs::create_dir_all(&scratch_tmpdir).unwrap();

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| {
        std::process::Command::new("git").arg("-C").arg(&wt).args(args).env("TMPDIR", &scratch_tmpdir).output().unwrap()
    };
    for i in 0..3 {
        std::fs::write(wt.join(format!("g{i}")), "x\n").unwrap();
        git(&["add", &format!("g{i}")]);
        assert!(git(&["commit", "-qm", &format!("x{i}")]).status.success());
        let push = git(&["push", "origin", &format!("HEAD:refs/heads/push{i}")]);
        assert!(push.status.success(), "push {i} failed: {}", out_text(&push));
    }

    let leftover: Vec<_> = std::fs::read_dir(&scratch_tmpdir).unwrap().filter_map(|e| e.ok()).map(|e| e.file_name()).collect();
    assert!(leftover.is_empty(), "the pre-push wrapper's stdin buffer leaked: {leftover:?}");
}

/// The wrapper's buffering `cat >"$stdin_buf"` must honour its own exit
/// status: a copy that fails partway (disk full, an I/O error) after
/// writing one or more complete ref lines hands both the foreign hook and
/// the guard a truncated-but-nonempty ref list, and the guard passes the
/// cut-off ref unchecked (an empty list is a pass, so the wrapper's refusal
/// is the only net). Simulated here with a stub `cat` ahead on PATH that
/// writes one line then exits 1 — the wrapper must refuse before either the
/// foreign hook or the guard ever runs, which a marker file from each
/// proves.
#[test]
fn a_failed_stdin_buffer_copy_refuses_before_either_hook_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let foreign_ran = f.tmp.path().join("foreign-ran");
    let guard_ran = f.tmp.path().join("guard-ran");
    let hook = hooks_dir(&repo).join("pre-push");
    let foreign = format!("#!/bin/sh\n: >{}\nexit 0\n", foreign_ran.display());
    std::fs::write(&hook, &foreign).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    // A guard-ran marker is written by wrapping the installed guard binary
    // itself, since the guard script's own content isn't ours to edit for a
    // test — a thin stub ahead on PATH under the guard's own name would not
    // be reached (the wrapper execs it by absolute path). Instead: rename
    // the installed guard aside and put a marker-writing stand-in at its
    // exact path, since that's the one thing the failed copy must never
    // reach regardless of how it's implemented.
    let guard_path = hooks_dir(&repo).join("commit-identity-guard-pre-push");
    std::fs::write(&guard_path, format!("#!/bin/sh\n: >{}\nexit 0\n", guard_ran.display())).unwrap();
    let mut perms = std::fs::metadata(&guard_path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&guard_path, perms).unwrap();

    let stub_bin = f.tmp.path().join("stub-bin");
    std::fs::create_dir_all(&stub_bin).unwrap();
    let stub_cat = stub_bin.join("cat");
    std::fs::write(&stub_cat, "#!/bin/sh\necho refs/heads/main\nexit 1\n").unwrap();
    let mut perms = std::fs::metadata(&stub_cat).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&stub_cat, perms).unwrap();
    let real_path = std::env::var("PATH").unwrap_or_default();
    let stubbed_path = format!("{}:{real_path}", stub_bin.display());

    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    std::process::Command::new("git").arg("-C").arg(&wt).args(["add", "g"]).output().unwrap();
    assert!(std::process::Command::new("git").arg("-C").arg(&wt).args(["commit", "-qm", "x"]).output().unwrap().status.success());
    let push = std::process::Command::new("git")
        .arg("-C")
        .arg(&wt)
        .args(["push", "origin", "HEAD:refs/heads/stub"])
        .env("PATH", &stubbed_path)
        .output()
        .unwrap();
    assert!(!push.status.success(), "a push whose stdin buffer copy failed was not refused: {}", out_text(&push));
    assert!(
        String::from_utf8_lossy(&push.stderr).contains("could not buffer the pre-push ref list"),
        "refused for a reason other than the failed copy: {}",
        out_text(&push)
    );
    assert!(!foreign_ran.exists(), "the foreign hook ran despite the buffering copy having failed");
    assert!(!guard_ran.exists(), "the guard ran despite the buffering copy having failed");
}

/// `COMMIT_IDENTITY_OVERRIDE` is the one legitimate way past the guard, same
/// escape as the pre-commit half, and it must reach the push side too.
#[test]
fn the_pre_push_guard_override_escape_lets_a_foreign_email_push_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    assert!(git(&["commit", "-qm", "x"]).status.success());
    let sha = String::from_utf8(git(&["rev-parse", "HEAD"]).stdout).unwrap().trim().to_string();
    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    assert!(git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]).status.success());

    let push = std::process::Command::new("git")
        .arg("-C")
        .arg(&wt)
        .args(["push", "origin", "HEAD:refs/heads/replay"])
        .env("COMMIT_IDENTITY_OVERRIDE", "release bot")
        .output()
        .unwrap();
    assert!(push.status.success(), "override did not let the push through: {}", out_text(&push));
    assert!(String::from_utf8_lossy(&push.stderr).contains("release bot"), "override did not name its reason: {}", out_text(&push));
}

/// Whatever real pre-push hook a repo already had (tests, a size check) is
/// preserved and still runs, same guarantee as for the pre-commit slot —
/// and, unlike a foreign hook that merely `exit 0`s without touching
/// stdin, this one actually reads and discards the ref list the way a real
/// pre-push hook typically does (a `while read` loop over stdin, same shape
/// as `git`'s own `pre-push.sample`). A foreign hook that drains stdin
/// before the guard gets a turn starves the guard's own `while read` and
/// lets it exit 0 having checked nothing — this is the regression test for
/// the stdin-buffering fix that closes that hole, run through a real
/// dispatch-installed wrapper rather than the guard script called directly.
#[test]
fn a_foreign_pre_push_hook_is_preserved_and_the_guard_still_refuses_a_replayed_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-push");
    let foreign = "#!/bin/sh\nwhile read -r a b c d; do :; done\nexit 0\n";
    std::fs::write(&hook, foreign).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused over a foreign pre-push hook: {}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-push.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), foreign, "the foreign pre-push hook was not preserved");

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    assert!(git(&["commit", "-qm", "x"]).status.success());
    let sha = String::from_utf8(git(&["rev-parse", "HEAD"]).stdout).unwrap().trim().to_string();
    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    assert!(git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]).status.success());
    let bad = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(!bad.status.success(), "a replayed foreign-email commit was pushed over a taken-over foreign hook: {}", out_text(&bad));
    let bad_err = String::from_utf8_lossy(&bad.stderr);
    assert!(bad_err.contains("commit-identity guard (pre-push)"), "{bad_err}");
    // Names the actual mismatched email, not just the empty-push note
    // ("no ref updates on stdin") — proves the guard actually enumerated the
    // pushed commit through the stdin-draining foreign hook, rather than
    // merely refusing everything a foreign hook happens to consume stdin
    // from (which would be an availability bug of its own, not a fix).
    assert!(bad_err.contains("real@gmail.com"), "refused for a reason other than the mismatched email: {bad_err}");

    // A correctly-configured push through the same stdin-draining foreign
    // hook must still succeed — the buffering fix, not just a blanket
    // "stdin exhausted, refuse" fallback.
    git(&["checkout", "-q", "implement-395"]);
    git(&["branch", "-qD", "replay"]);
    std::fs::write(wt.join("h"), "y\n").unwrap();
    git(&["add", "h"]);
    assert!(git(&["commit", "-qm", "y"]).status.success());
    let good = git(&["push", "origin", "HEAD:refs/heads/good"]);
    assert!(good.status.success(), "a correctly-configured push was refused through a stdin-draining foreign hook: {}", out_text(&good));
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

/// A foreign hook that neither names the guard nor calls it: a text-match
/// ownership check would have refused dispatch entirely over this one.
/// Taking ownership means dispatch proceeds and the guard runs anyway.
#[test]
fn a_foreign_hook_with_no_guard_reference_is_taken_over_and_still_refuses_a_foreign_email_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\nexit 0\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused over a foreign hook: {}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

/// A hook that echoes the guard's name on a non-comment line without ever
/// invoking it — exactly what a text-match check would accept as proof the
/// guard ran.
#[test]
fn a_spoofed_hook_that_only_echoes_the_guards_name_still_refuses_a_foreign_email_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\necho commit-identity-guard\nexit 0\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

/// A hook that does call the guard, then swallows its exit code with `||
/// true` — a text match sees the call and never notices the suppression.
#[test]
fn a_hook_that_calls_the_guard_then_swallows_its_failure_still_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\n\"$(dirname \"$0\")/commit-identity-guard\" || true\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

/// A foreign hook with no executable bit — git would never have run it at
/// all, and a text-match acceptance path would never check for this either.
/// Taking ownership forces it, and the final `pre-commit`, executable.
#[test]
fn a_non_executable_foreign_hook_is_taken_over_and_still_refuses_a_foreign_email_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\nexit 0\n").unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o644);
    std::fs::set_permissions(&hook, perms).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let installed = std::fs::metadata(&hook).unwrap().permissions();
    assert!(std::os::unix::fs::PermissionsExt::mode(&installed) & 0o111 != 0, "installed pre-commit is not executable");
    refuses_a_foreign_email_commit(&repo, "395");
}

/// Ownership is taken once: the foreign hook is moved aside under a stable
/// name on the first dispatch, and a second dispatch — the wrapper already
/// in place — leaves both files alone.
#[test]
fn a_foreign_hook_is_moved_aside_once_then_left_alone_on_a_second_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let foreign_text = "#!/bin/sh\necho foreign-check\n\"$(dirname \"$0\")/commit-identity-guard\" || exit 1\n";
    std::fs::write(&hook, foreign_text).unwrap();
    let out1 = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out1.status.success(), "{}", out_text(&out1));
    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), foreign_text);
    let wrapper_after_first = std::fs::read_to_string(&hook).unwrap();
    assert_ne!(wrapper_after_first, foreign_text, "the foreign hook was left in place as pre-commit instead of moved aside");

    let out2 = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out2.status.success(), "{}", out_text(&out2));
    assert_eq!(std::fs::read_to_string(&hook).unwrap(), wrapper_after_first, "wrapper rewritten on a second dispatch");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), foreign_text, "moved-aside hook touched on a second dispatch");
}

/// A stale version of the lane's own wrapper — the same comment a real
/// wrapper carries, but not byte-identical to the wrapper text this build
/// installs, exactly as a wrapper written by an earlier build of the lane
/// would read. Ownership is byte-identity only, so this is foreign like any
/// other hook: displaced to `pre-commit.foreign` and run by the fresh
/// wrapper before the guard — harmless, since its own body is the older
/// two-line form (`exec .../commit-identity-guard`), not self-referential.
/// The guard still runs and still refuses a foreign-email commit.
#[test]
fn a_stale_lane_wrapper_with_different_bytes_is_displaced_like_any_foreign_hook_and_the_guard_still_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let stale = "#!/bin/sh\n# lane commit-identity guard wrapper (#934)\nexec \"$(dirname \"$0\")/commit-identity-guard\"\n";
    std::fs::write(&hook, stale).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), stale, "a stale lane wrapper was not displaced");
    assert_ne!(std::fs::read_to_string(&hook).unwrap(), stale, "the stale wrapper was left in place instead of replaced");
    refuses_a_foreign_email_commit(&repo, "395");
}

/// A foreign hook that carries the exact comment phrase a real lane wrapper
/// uses — "lane commit-identity guard wrapper" — without being byte-identical
/// to the current wrapper, and without actually invoking the guard: the
/// spoof a marker-based (or any other source-text) ownership check would
/// fall for, skipping the takeover entirely and leaving the guard never
/// installed. Byte-identity means this is foreign like any other hook.
#[test]
fn a_hook_that_spoofs_the_wrapper_comment_is_still_taken_over_and_the_guard_still_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let spoofed = "#!/bin/sh\n# lane commit-identity guard wrapper — nothing else here\nexit 0\n";
    std::fs::write(&hook, spoofed).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), spoofed, "a marker-spoofing hook was not taken over");
    refuses_a_foreign_email_commit(&repo, "395");
}

/// The same spoof, but with no executable bit — the exec-bit path
/// intersecting the marker spoof. Must still end up guarded.
#[test]
fn a_non_executable_hook_that_spoofs_the_wrapper_comment_is_still_taken_over_and_the_guard_still_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let spoofed = "#!/bin/sh\n# lane commit-identity guard wrapper — nothing else here\nexit 0\n";
    std::fs::write(&hook, spoofed).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o644);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), spoofed, "a non-executable marker-spoofing hook was not taken over");
    let installed = std::fs::metadata(&hook).unwrap().permissions();
    assert!(std::os::unix::fs::PermissionsExt::mode(&installed) & 0o111 != 0, "installed pre-commit is not executable");
    refuses_a_foreign_email_commit(&repo, "395");
}

/// `pre-commit.foreign` already holds a hook from an earlier takeover; a
/// second, different hook has since been installed as `pre-commit` (husky, a
/// setup script, a hand edit). Overwriting the slot would destroy the first
/// preserved hook with no record — refuse instead.
#[test]
fn a_pre_commit_foreign_already_holding_a_different_hook_refuses_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let foreign_slot = hooks_dir(&repo).join("pre-commit.foreign");
    std::fs::write(&foreign_slot, "#!/bin/sh\necho old-foreign\nexit 0\n").unwrap();
    std::fs::write(&hook, "#!/bin/sh\necho new-foreign\nexit 0\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(!out.status.success(), "dispatch went ahead over a foreign-slot collision");
    assert!(out_text(&out).contains("pre-commit.foreign"), "{}", out_text(&out));
    assert_eq!(std::fs::read_to_string(&foreign_slot).unwrap(), "#!/bin/sh\necho old-foreign\nexit 0\n", "existing foreign hook clobbered");
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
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

#[test]
fn a_derived_controller_that_is_a_named_herdr_agent_is_briefed_by_that_name() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-ctl"}},{"agent_session":{"value":"sid-other"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "410"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-410 /implement 410 --tier heavy --controller \"skills-dc\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn a_controller_whose_herdr_agent_is_unnamed_keeps_its_session_name() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    f.set_agents(r#"[{"agent":"claude","agent_session":{"value":"sid-ctl"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "411"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("--controller \"skills-ctl\""), "{}", f.calls());
}

#[test]
fn a_failed_agent_listing_refuses_instead_of_briefing_the_session_name() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_LIST_FAIL", "true")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "412"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "412", "herdr agent list"), "{}", out_text(&out));
    assert!(!f.calls().contains("herdr agent prompt"), "{}", f.calls());
}

#[test]
fn a_herdr_agent_name_holding_a_double_quote_is_refused_not_dropped() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    f.set_agents(r#"[{"name":"say \"hi\"","agent_session":{"value":"sid-ctl"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "413"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "413", "double quote"), "{}", out_text(&out));
}

#[test]
fn a_controller_record_with_no_session_id_refuses_even_when_a_named_agent_exists() {
    let f = Fixture::new();
    f.reset_home(true);
    let pid = std::process::id() as i32;
    let stat = lane::proc_info::read_stat(pid).unwrap();
    std::fs::write(
        f.session_file(),
        format!(r#"{{"pid":{pid},"procStart":"{}","name":"skills-ctl"}}"#, stat.start),
    )
    .unwrap();
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-ctl"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "414"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "414", "no sessionId"), "{}", out_text(&out));
    assert!(!f.calls().contains("herdr agent prompt"), "{}", f.calls());
}

fn workers_file(f: &Fixture) -> std::path::PathBuf {
    f.home().join(".claude/sessions").join(format!("{}.workers.jsonl", std::process::id()))
}

#[test]
fn a_dispatch_appends_a_worker_record_for_the_controllers_own_session() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-415");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "415"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1, "{records:?}");
    let r = &records[0];
    assert_eq!(r.agent, "sudokumaker-custom-constrain-415");
    assert_eq!(r.tickets, vec!["415".to_string()]);
    assert_eq!(r.branch, "implement-415");
    assert_eq!(r.workspace, wt.display().to_string());
    assert_eq!(r.repo, "caneff/sudokumaker-custom-constraints");
    assert_eq!(r.cleanup, format!("cd {} && merge-cleanup implement-415 --repo {}", repo.display(), repo.display()));
    assert!(!r.chris_merges);
    assert!(!r.dispatched_at.is_empty(), "dispatched_at should be stamped");
    assert_eq!(r.proc_start, f.own_proc_start(), "#964 fix round 1: the record must carry the controller session's own starttime");
}

/// #1087: the record's `workspace` is `canonical_workspace_path`'s output,
/// not the raw spelling of the path dispatch built. `primary` comes from git
/// and is already real, so the raw spelling differs only when a component
/// below it is a symlink: `.claude` here. Only a dispatch that calls the
/// helper writes the resolved path.
#[test]
fn a_dispatch_through_a_symlinked_claude_dir_records_the_canonical_workspace() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let real_claude = repo.parent().unwrap().join("real-claude");
    std::fs::create_dir_all(real_claude.join("worktrees")).unwrap();
    std::os::unix::fs::symlink(&real_claude, repo.join(".claude")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "415"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1, "{records:?}");
    let raw = repo.join(".claude/worktrees/implement-415");
    let canonical = real_claude.canonicalize().unwrap().join("worktrees/implement-415");
    assert_ne!(raw, canonical, "the raw spelling must differ for this test to mean anything");
    assert_eq!(records[0].workspace, canonical.display().to_string());
}

#[test]
fn a_clumps_worker_record_carries_every_ticket_lowest_first() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "420", "416"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1);
    assert_eq!(records[0].tickets, vec!["416".to_string(), "420".to_string()]);
    assert_eq!(records[0].branch, "implement-416");
}

#[test]
fn a_ready_for_human_worker_records_chris_merges() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "417"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1);
    assert!(records[0].chris_merges);
}

#[test]
fn two_dispatches_from_one_controller_append_two_records() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    assert!(f.dispatch(&["--repo", repo.to_str().unwrap(), "418"], &default_scenario()).status.success());
    assert!(f.dispatch(&["--repo", repo.to_str().unwrap(), "419"], &default_scenario()).status.success());
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 2, "{records:?}");
    assert_eq!(records[0].branch, "implement-418");
    assert_eq!(records[1].branch, "implement-419");
}

#[test]
fn an_explicit_controller_flag_resolved_only_through_the_herdr_hop_still_gets_a_record() {
    let f = Fixture::new();
    f.reset_home(true);
    // The flag ("skills-dc") is neither the live session's own name
    // ("skills-ctl", from reset_home) nor its sessionId directly — only
    // herdr's agent_session.value ties it back to the live session
    // (sid-test, the fixture's fixed sessionId) that resolve_controller_pid
    // must still find.
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-test"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "skills-dc", "421"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1, "{records:?}");
    assert_eq!(records[0].branch, "implement-421");
}

#[test]
fn a_controller_that_resolves_to_no_live_session_dispatches_with_no_record_and_no_failure() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Names no live session and no herdr agent: the dispatch still succeeds
    // (the brief only needs a string to print), but nothing can be resolved
    // to a pid, so no record is written and nothing panics over it.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "nobody-home", "422"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!workers_file(&f).exists(), "no controller record file should be created");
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

#[test]
fn a_stalled_fetch_fails_fast_under_the_bound_instead_of_pinning_the_claim_lock() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    install_hanging_fetch_git(&f);
    let scenario = with(&default_scenario(), &[("LANE_FETCH_TIMEOUT_MS", "200")]);
    let start = std::time::Instant::now();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(start.elapsed() < std::time::Duration::from_secs(5), "waited {:?} past a 200ms fetch bound", start.elapsed());
    assert!(refused(&out, &f.calls(), &repo, "395", "git fetch"), "{}", out_text(&out));
}

#[test]
fn a_documentation_label_on_a_ticket_targeting_a_skill_body_dispatches_heavy_and_strips_it() {
    // The filer's hand-put `documentation` label must not send a `SKILL.md`
    // change out at light tier, where the worker would push it straight to
    // main.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(
        &default_scenario(),
        &[
            ("GH_LABELS", "documentation,ready-for-agent"),
            ("GH_BODY", "Reword the step in `multi-axis-code-review/SKILL.md` § 6."),
        ],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "403"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(calls.contains("/implement 403 --tier heavy"), "{calls}");
    assert!(!calls.contains("--tier light"), "{calls}");
    assert!(
        calls.lines().any(|l| l
            == format!("gh issue edit 403 --repo {SLUG} --remove-label ready-for-agent --remove-label documentation --add-label in-progress --add-assignee @me")),
        "{calls}"
    );
    let text = out_text(&out);
    assert!(text.contains("documentation label stripped") && text.contains("multi-axis-code-review/SKILL.md"), "{text}");
}

#[test]
fn a_documentation_ticket_naming_a_script_build_file_or_unlisted_path_dispatches_heavy_and_strips_it() {
    // Body tokens that call something code past file extensions; these are
    // those shapes at the dispatch seam, not only at `first_code_target`.
    for (body, target) in [
        ("Tidy the usage text in `bin/implement-dispatch`.", "bin/implement-dispatch"),
        ("Add a `lint` target to the Makefile.", "Makefile"),
        ("Note in .githooks/pre-push why it buffers stdin.", ".githooks/pre-push"),
        (r"Reword the comment in bin\implement-dispatch.", "bin/implement-dispatch"),
        ("Fix the doc comment in src/main.dart.", "src/main.dart"),
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_LABELS", "documentation,ready-for-agent"), ("GH_BODY", body)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "403"], &scenario);
        assert!(out.status.success(), "{body}: {}", out_text(&out));
        let calls = f.calls();
        assert!(calls.contains("/implement 403 --tier heavy"), "{body}: {calls}");
        assert!(
            calls.lines().any(|l| l
                == format!("gh issue edit 403 --repo {SLUG} --remove-label ready-for-agent --remove-label documentation --add-label in-progress --add-assignee @me")),
            "{body}: {calls}"
        );
        let text = out_text(&out);
        assert!(text.contains("documentation label stripped") && text.contains(target), "{body}: {text}");
    }
}

#[test]
fn a_documentation_ticket_naming_only_prose_stays_light_and_keeps_its_label() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(
        &default_scenario(),
        &[("GH_LABELS", "documentation,ready-for-agent"), ("GH_BODY", "Add `docs/research/note.md` and update AGENTS.md.")],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "403"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("/implement 403 --tier light"), "{}", f.calls());
    assert!(!f.calls().contains("--remove-label documentation"), "{}", f.calls());
}

#[test]
fn an_unreadable_body_dispatches_heavy_and_keeps_the_documentation_label() {
    // Class 1: a failed read must not pass for "names no code", and it is no
    // evidence the label was wrong, so it is not removed either.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "documentation,ready-for-agent"), ("GH_BODY_FAIL_403", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "403"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(calls.contains("/implement 403 --tier heavy"), "{calls}");
    assert!(!calls.contains("--remove-label documentation"), "{calls}");
    assert!(out_text(&out).contains("body unreadable, dispatched heavy: #403"), "{}", out_text(&out));
}

fn seed_run_file(f: &Fixture, dir: Option<&std::path::Path>, id: &str) {
    let dir = dir.map(std::path::Path::to_path_buf).unwrap_or_else(|| f.home().join(".cache/spec-run"));
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join(format!("{id}.json")), "{}").unwrap();
}

#[test]
fn a_run_id_is_carried_in_the_brief_so_the_worker_knows_a_run_file_is_under_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-2026-09-23-0700");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-2026-09-23-0700", "412"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(
        prompt_line(&f),
        "herdr agent prompt sudokumaker-custom-constrain-412 /implement 412 --tier heavy --controller \"skills-ctl\" --run run-2026-09-23-0700 --wait --until working --timeout 120000"
    );
    assert!(out_text(&out).contains("dispatched #412 (sonnet, heavy tier, run run-2026-09-23-0700, controller skills-ctl)"), "{}", out_text(&out));
}

#[test]
fn a_run_id_outside_the_run_file_grammar_is_refused_before_the_claim() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // runfile.py's own run-id grammar: a space or quote would split the
    // one-line brief, a `/` or `..` names no run file, empty names none.
    for bad in ["run x", "run\"x", "../run", "run..x", "-run", ".run", "", "run\n"] {
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", bad, "413"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "413", "run id"), "--run {bad:?}: {}", out_text(&out));
    }
}

#[test]
fn a_run_id_on_a_spec_dispatch_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-2026-09-23-0700", "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "--run"), "{}", out_text(&out));
}

#[test]
fn a_clumps_run_id_sits_before_the_clump_note() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-2026-09-23-0700");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-2026-09-23-0700", "--clump", "424", "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let line = prompt_line(&f);
    assert!(
        line.starts_with("herdr agent prompt sudokumaker-custom-constrain-423 /implement 423 424 --tier heavy --controller \"skills-ctl\" --run run-2026-09-23-0700 -- Clump:"),
        "{line}"
    );
}

#[test]
fn help_documents_the_run_flag() {
    let f = Fixture::new();
    let out = f.dispatch(&["--help"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let text = out_text(&out);
    for want in ["[--run <run-id>]", "no run file"] {
        assert!(text.contains(want), "help lacks {want:?}:\n{text}");
    }
}

#[test]
fn a_run_id_naming_no_run_file_is_refused_before_the_claim_and_the_prompt() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let runs = f.home().join("runs");
    std::fs::create_dir_all(&runs).unwrap();
    // A run file under the default dir does not count once the override
    // names another: the override is the only place looked.
    seed_run_file(&f, None, "run-typo");
    let scenario = with(&default_scenario(), &[("SPEC_RUN_CACHE_DIR", runs.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-typo", "414"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "414", "no run file"), "{}", out_text(&out));
    assert!(!f.calls().contains("herdr agent prompt"), "{}", f.calls());
    assert!(out_text(&out).contains(&runs.join("run-typo.json").display().to_string()), "{}", out_text(&out));
}

#[test]
fn a_directory_where_the_run_file_should_be_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::create_dir_all(f.home().join(".cache/spec-run/run-dir.json")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-dir", "415"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "415", "no run file"), "{}", out_text(&out));
}

#[test]
fn the_run_file_is_found_under_a_tilde_spec_run_cache_dir() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, Some(&f.home().join("runs")), "run-2026-09-23-0700");
    let scenario = with(&default_scenario(), &[("SPEC_RUN_CACHE_DIR", "~/runs")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-2026-09-23-0700", "416"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(prompt_line(&f).contains("--run run-2026-09-23-0700"), "{}", prompt_line(&f));
}

// implement-dispatch's git and gh subprocess calls must carry an OS-level
// timeout, like its herdr calls. These three tests pin that.

#[test]
fn no_unbounded_git_or_gh_call_remains_in_implement_dispatchs_reach() {
    // implement-dispatch's own source, plus the two shared modules it calls
    // into for every git/gh subprocess it runs one hop removed
    // (git_origin.rs, issue_state.rs, worktree.rs) — widened past
    // implement_dispatch.rs
    // alone (controller ruling on #849) so this witnesses "no unbounded
    // git/gh call in implement-dispatch" rather than passing because the
    // calls live one file over. Those two modules still expose their
    // plain, unbounded functions for merge-cleanup, which is untouched and
    // out of scope here (a sibling clump owns merge_cleanup.rs) — this test
    // checks only what implement-dispatch's own source calls, never what
    // those modules also expose for another caller.
    let manifest = env!("CARGO_MANIFEST_DIR");
    let dispatch_src = std::fs::read_to_string(format!("{manifest}/src/bin/implement_dispatch.rs")).unwrap();
    // Whitespace-insensitive: rustfmt wraps a call like `run_in(\n None,\n
    // "git",` onto several lines, and a patterns-on-one-line match would
    // pass a reverted-to-unbounded call unseen the moment it got
    // reformatted. Every pattern below is written with no whitespace of its
    // own to match a source stripped the same way.
    let stripped: String = dispatch_src.chars().filter(|c| !c.is_whitespace()).collect();

    let unbounded_direct = [
        "quiet_stdout(\"git\"",
        "quiet_stdout(\"gh\"",
        "quiet_ok(\"git\"",
        "quiet_ok(\"gh\"",
        "run(\"git\"",
        "run(\"gh\"",
        "run_in(None,\"git\"",
        "run_in(None,\"gh\"",
        "status(\"git\"",
        "status(\"gh\"",
        "quiet_stderr_ok(\"git\"",
        "quiet_stderr_ok(\"gh\"",
    ];
    for pat in unbounded_direct {
        assert!(!stripped.contains(pat), "implement_dispatch.rs still calls the unbounded helper {pat:?} (whitespace-insensitive)");
    }

    // The shared modules' plain functions are still there, for
    // merge-cleanup; implement-dispatch must call only their `_timeout`
    // siblings. Each pattern's trailing "(" is what keeps it from matching
    // its own `_timeout(`/`_bounded(` sibling as a false positive.
    // `worktree::primary(`: dispatch's own first git call, bounded via
    // `worktree::list_timeout`; `worktree::list` is controller-adopt's and
    // merge-cleanup's, out of scope.
    let unbounded_shared = [
        "git_origin::default_branch(",
        "git_origin::origin_slug(",
        "issue_state::read(",
        "issue_state::body(",
        "worktree::list(",
    ];
    for pat in unbounded_shared {
        assert!(!stripped.contains(pat), "implement_dispatch.rs still calls the unbounded shared function {pat:?}");
    }
}

#[test]
fn a_gh_call_that_hangs_fails_within_its_bound_naming_the_command_instead_of_hanging_forever() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Matches the refusal pass's `gh issue view 395 --repo ... --json
    // state,labels,assignees ...` — the earliest gh call implement-dispatch
    // makes, so nothing past it (the claim, the workspace) can have run.
    let scenario = with(&default_scenario(), &[("GH_HANG", "issue view"), ("LANE_GH_QUERY_TIMEOUT_MS", "200")]);
    let start = std::time::Instant::now();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let elapsed = start.elapsed();
    assert_eq!(out.status.code(), Some(75), "a timed-out read is a failed read: {}", out_text(&out));
    assert!(elapsed < std::time::Duration::from_secs(3), "waited {elapsed:?} past a 200ms bound");
    let text = out_text(&out).to_lowercase();
    assert!(text.contains("gh") && text.contains("timed out"), "{}", out_text(&out));
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn a_show_ref_that_hangs_fails_instead_of_being_read_as_branch_absent() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Targets exactly the branch-existence check's ref
    // (`refs/heads/implement-395`), not the bare substring "show-ref": this
    // fixture's clone has no `origin/HEAD`, so `default_branch_timeout` makes
    // its own show-ref call to probe for "main" — a broader pattern hangs
    // that call too, and the "timed out" text this test asserts on can come
    // from there instead of from the branch-existence check it means to
    // witness.
    let scenario = with(&default_scenario(), &[("LANE_GIT_QUERY_TIMEOUT_MS", "200")]);
    let start = std::time::Instant::now();
    let out = f.dispatch_with_git_hang(&["--repo", repo.to_str().unwrap(), "395"], &scenario, "refs/heads/implement-395");
    let elapsed = start.elapsed();
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(elapsed < std::time::Duration::from_secs(3), "waited {elapsed:?} past a 200ms bound");
    let text = out_text(&out).to_lowercase();
    assert!(text.contains("show-ref") && text.contains("timed out"), "{}", out_text(&out));
    // The failure must be reported as a timeout, never silently read as
    // "the branch doesn't exist" (which would let dispatch carry on).
    assert!(!text.contains("already exists"), "{}", out_text(&out));
    assert!(!f.calls().contains("worktree open"), "{}", f.calls());
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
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

#[test]
fn spec_mode_on_a_multi_slice_spec_creates_and_pushes_its_integration_branch_off_origin_default() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let origin = origin_of(&f, name);
    assert_eq!(git_out(&origin, &["rev-parse", "--verify", "-q", "refs/heads/spec-395"]), git_out(&origin, &["rev-parse", "refs/heads/main"]));
    assert!(out_text(&out).contains("integration branch: spec-395 (created)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_reuses_an_existing_integration_branch_without_moving_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let landed = push_integration_branch(&repo, "spec-395");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&origin_of(&f, name), &["rev-parse", "refs/heads/spec-395"]), landed, "the integration branch moved");
    assert_eq!(git_out(&repo.join(".claude/worktrees/spec-395"), &["rev-parse", "HEAD"]), landed);
    assert!(out_text(&out).contains("integration branch: spec-395 (reused)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_on_a_one_slice_spec_creates_no_integration_branch() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&origin_of(&f, name), &["rev-parse", "--verify", "-q", "refs/heads/spec-395"]), "", "a one-slice spec got an integration branch");
    assert!(out_text(&out).contains("integration branch: none (1 slice)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_refuses_when_its_slice_count_cannot_be_read() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "slices of #395"), "{}", out_text(&out));
}

#[test]
fn a_slice_of_a_spec_with_an_integration_branch_builds_on_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let landed = push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), landed, "the slice did not branch from origin/spec-500");
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "spec-500");
    let prompt = prompt_line(&f);
    assert!(prompt.contains("/implement 395 --tier heavy --controller \"skills-ctl\" -- Slice of spec #500"), "{prompt}");
    assert!(prompt.contains("gh pr create --base spec-500"), "no PR base in the brief: {prompt}");
    // A slice runs the resolver's per-change command like any ticket, never a
    // hard-coded `--changed` narrowing.
    assert!(
        prompt.contains("selector_check.py command --root . --slice --base origin/spec-500"),
        "no per-change command diffing against the spec branch in the brief: {prompt}"
    );
    assert!(!prompt.contains("--changed"), "the brief hard-codes a narrowing: {prompt}");
    assert!(prompt.contains("merge origin/spec-500 in"), "no merge-in base in the brief: {prompt}");
    assert!(prompt.contains("no review wave"), "the brief does not say the slice runs no review wave: {prompt}");
    assert!(out_text(&out).contains("slice of #500 on spec-500"), "{}", out_text(&out));
}

/// `gh issue view --json comments` for a spec: one row per comment, as
/// (author association, minimized, url, body).
fn comments_json(rows: &[(&str, bool, &str, &str)]) -> String {
    let rows: Vec<serde_json::Value> = rows
        .iter()
        .map(|(who, hidden, url, body)| serde_json::json!({"authorAssociation": who, "isMinimized": hidden, "url": url, "body": body}))
        .collect();
    serde_json::json!({ "comments": rows }).to_string()
}

fn summary_comment(sha: &str) -> String {
    format!("## Exploration summary\n\n<!-- exploration-summary {sha} -->\n<!-- agent-status -->")
}

/// Dispatches slice #395 of spec #500 with `extra` in the scenario.
fn dispatch_slice_of_500(extra: &[(&str, &str)]) -> (String, String) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let mut vars = vec![("GH_PARENT_395", "500")];
    vars.extend_from_slice(extra);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &with(&default_scenario(), &vars));
    assert!(out.status.success(), "{}", out_text(&out));
    (prompt_line(&f), out_text(&out))
}

#[test]
fn a_slice_brief_links_the_specs_newest_exploration_summary_and_says_the_code_wins() {
    let old = summary_comment(&"a".repeat(40));
    let new = summary_comment(&"b".repeat(40));
    // Newer, but not the summary: a stranger's, a hidden one, and a quote of
    // the marker inside a line.
    let forged = summary_comment(&"c".repeat(40));
    // A whole marker ending its line, so only the line-start rule rejects it.
    let quoted = format!("see <!-- exploration-summary {} -->", "d".repeat(40));
    let unstamped = summary_comment("main");
    let short = summary_comment(&"e".repeat(12));
    let comments = comments_json(&[
        ("OWNER", false, "https://x/c/1", &old),
        ("OWNER", false, "https://x/c/2", &new),
        ("NONE", false, "https://x/c/3", &forged),
        ("OWNER", true, "https://x/c/4", &forged),
        ("OWNER", false, "https://x/c/5", &quoted),
        ("OWNER", false, "https://x/c/6", &unstamped),
        ("OWNER", false, "https://x/c/7", &short),
    ]);
    let (prompt, report) = dispatch_slice_of_500(&[("GH_COMMENTS_500", &comments)]);
    let want = format!("Exploration summary of spec #500, as of commit {}: https://x/c/2", "b".repeat(40));
    assert!(prompt.contains(&want), "{prompt}");
    assert!(prompt.contains("the code wins over the summary"), "{prompt}");
    assert!(report.contains("exploration summary: https://x/c/2"), "{report}");
}

#[test]
fn a_slice_of_a_spec_with_no_exploration_summary_says_so_and_links_none() {
    let (prompt, report) = dispatch_slice_of_500(&[]);
    assert!(!prompt.to_lowercase().contains("exploration"), "{prompt}");
    assert!(report.contains("exploration summary: none on #500"), "{report}");
}

#[test]
fn a_summary_that_cannot_be_read_is_reported_as_unread_never_as_none() {
    for (key, value) in [("GH_COMMENTS_FAIL_500", "1"), ("GH_COMMENTS_500", ""), ("GH_COMMENTS_500", "{}")] {
        let (prompt, report) = dispatch_slice_of_500(&[(key, value)]);
        assert!(!prompt.to_lowercase().contains("exploration"), "{prompt}");
        assert!(report.contains("exploration summary: not read from #500"), "{key}={value}: {report}");
        assert!(!report.contains("exploration summary: none"), "{key}={value}: {report}");
    }
}

#[test]
fn a_subagent_slice_prompt_and_report_carry_the_exploration_summary() {
    let comments = comments_json(&[("OWNER", false, "https://x/c/1", &summary_comment(&"a".repeat(40)))]);
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_COMMENTS_500", &comments)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.contains("Exploration summary of spec #500, as of commit"), "{prompt}");
    assert!(prompt.contains("https://x/c/1"), "{prompt}");
    assert!(out_text(&out).contains("exploration summary: https://x/c/1"), "{}", out_text(&out));
}

/// A spec run's dispatch of #395 where its spec has no integration branch.
fn dispatch_one_slice(extra: &[(&str, &str)]) -> (String, String) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-1", "395"], &with(&default_scenario(), extra));
    assert!(out.status.success(), "{}", out_text(&out));
    (prompt_line(&f), out_text(&out))
}

#[test]
fn a_one_slice_specs_worker_gets_the_exploration_summary_too() {
    let comments = comments_json(&[("OWNER", false, "https://x/c/1", &summary_comment(&"a".repeat(40)))]);
    let (prompt, report) = dispatch_one_slice(&[("GH_PARENT_395", "500"), ("GH_COMMENTS_500", &comments)]);
    assert!(prompt.contains("Exploration summary of spec #500, as of commit"), "{prompt}");
    assert!(report.contains("exploration summary: https://x/c/1"), "{report}");

    let (prompt, report) = dispatch_one_slice(&[("GH_PARENT_FAIL_395", "1")]);
    assert!(!prompt.contains("Exploration"), "{prompt}");
    assert!(report.contains("exploration summary: not read"), "{report}");

    // A ticket with no parent has no spec to summarize.
    let (_, report) = dispatch_one_slice(&[]);
    assert!(!report.contains("exploration summary"), "{report}");
}

#[test]
fn a_slice_is_heavy_even_when_it_carries_the_documentation_label() {
    // Light tier pushes to the default branch with no PR, the wrong shape
    // for a slice whatever its label says.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_LABELS", "documentation,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = prompt_line(&f);
    assert!(prompt.contains("/implement 395 --tier heavy "), "{prompt}");
    assert!(!prompt.contains("--tier light"), "{prompt}");
    assert!(out_text(&out).contains("heavy tier"), "{}", out_text(&out));
}

#[test]
fn a_lone_ticket_dispatches_from_origin_default_even_with_an_integration_branch_on_origin() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    // No GH_PARENT_395: the parent endpoint answers 404, no parent.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), git_out(&repo, &["rev-parse", "origin/main"]));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "", "a lone ticket got a base key");
    let prompt = prompt_line(&f);
    assert!(prompt.contains("/implement 395 --tier heavy --controller \"skills-ctl\" --wait"), "{prompt}");
    assert!(!prompt.to_lowercase().contains("slice"), "{prompt}");
}

#[test]
fn a_slice_whose_spec_has_no_integration_branch_dispatches_from_origin_default() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Another spec's integration branch exists; this slice's spec has none.
    push_integration_branch(&repo, "spec-600");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    // Red here, not below, when a parent with no origin/spec-500 is read as
    // a slice: its worktree add from origin/spec-500 fails.
    assert!(out.status.success(), "a slice of a spec with no integration branch must dispatch from origin/main: {}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), git_out(&repo, &["rev-parse", "origin/main"]));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
    let prompt = prompt_line(&f);
    assert!(!prompt.to_lowercase().contains("slice"), "{prompt}");
}

#[test]
fn a_parent_that_cannot_be_read_refuses_the_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "parent of #395"), "{}", out_text(&out));
}

#[test]
fn a_clump_mixing_a_slice_with_a_lone_ticket_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "395", "396"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "one base"), "{}", out_text(&out));
}

#[test]
fn a_clump_of_slices_of_one_spec_builds_on_its_integration_branch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let landed = push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_PARENT_396", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "395", "396"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo.join(".claude/worktrees/implement-395"), &["rev-parse", "HEAD"]), landed);
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "spec-500");
}

#[test]
fn spec_mode_refuses_a_spec_with_no_linked_slices() {
    // A spec is labelled when /to-tickets slices it, so no sub-issue means
    // its slices are not linked, not that it has none.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "0")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has no sub-issues"), "{}", out_text(&out));
    // The refusal names the missing step, not only the link command.
    assert!(out_text(&out).contains("/to-tickets"), "{}", out_text(&out));
}

/// One page of `issues/<n>/sub_issues`, as `gh api --paginate --slurp` prints it.
fn sub_issues(rows: &[(u32, &str, &str)]) -> String {
    let rows: Vec<String> = rows
        .iter()
        .map(|(n, state, label)| format!("{{\"number\":{n},\"state\":\"{state}\",\"labels\":[{{\"name\":\"{label}\"}}]}}"))
        .collect();
    format!("[[{}]]", rows.join(","))
}

#[test]
fn spec_mode_refuses_a_spec_with_an_open_needs_info_slice_naming_it_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows = sub_issues(&[(396, "open", "ready-for-agent"), (397, "open", "needs-info"), (398, "open", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397, #398"), "{}", out_text(&out));
}

#[test]
fn spec_mode_refuses_a_spec_whose_one_open_slice_is_needs_info_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows = sub_issues(&[(397, "open", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "1"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397"), "{}", out_text(&out));
}

#[test]
fn resume_does_not_check_for_a_needs_info_slice_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    keep_spec_workspace(&repo);
    let rows = sub_issues(&[(397, "open", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn spec_mode_dispatches_when_no_open_slice_is_needs_info_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // A closed slice keeps its old label and holds nothing.
    let rows = sub_issues(&[(396, "open", "ready-for-agent"), (397, "closed", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "2"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("issues/395/sub_issues"), "the slices were never read: {}", f.calls());
}

#[test]
fn spec_mode_refuses_when_its_slices_labels_cannot_be_read_2333() {
    for (key, value) in [("GH_SUBISSUE_LIST_FAIL_395", "1"), ("GH_SUBISSUE_LIST_395", ""), ("GH_SUBISSUE_LIST_395", "[[{\"number\":396},{\"number\":397}]]"), ("GH_SUBISSUE_LIST_395", "[[]]")] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "2"), (key, value)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "cannot read the slices' labels of #395"), "{key}={value}: {}", out_text(&out));
        assert_eq!(out.status.code(), Some(75), "{key}={value}: a failed read must exit as one: {}", out_text(&out));
    }
}

/// One page of the open needs-info listing, as `gh api --paginate --slurp` prints it.
fn needs_info_list(rows: &[(u32, &str)]) -> String {
    let rows: Vec<String> = rows.iter().map(|(n, body)| format!("{{\"number\":{n},\"body\":{}}}", serde_json::to_string(body).unwrap())).collect();
    format!("[[{}]]", rows.join(","))
}

#[test]
fn spec_mode_refuses_a_needs_info_slice_tied_only_by_its_body_line_2335() {
    for body in [
        "Part of #395\n",
        "## Parent\n\n#395\n",
        "Part of [Spec: x](https://github.com/caneff/sudokumaker-custom-constraints/issues/395).\n",
        "## Parent\n\n- https://github.com/Caneff/SudokuMaker-Custom-Constraints/issues/395\n",
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let rows = needs_info_list(&[(397, body)]);
        let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_NEEDS_INFO_LIST", &rows)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn spec_mode_names_linked_and_body_only_needs_info_slices_once_each_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let linked = sub_issues(&[(398, "open", "needs-info")]);
    let listed = needs_info_list(&[(398, "Part of #395"), (397, "Part of #395")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUE_LIST_395", &linked), ("GH_NEEDS_INFO_LIST", &listed)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397, #398\n"), "{}", out_text(&out));
}

#[test]
fn spec_mode_dispatches_past_needs_info_issues_that_are_not_its_slices_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let others = needs_info_list(&[
        (397, "Part of #500"),
        (398, "Part of #3950"),
        (399, "```\nPart of #395\n```\n"),
        (400, "## Parent\n\nhttps://github.com/caneff/other/issues/395\n"),
        (401, "## Parent\n\nsee other/repo#395\n"),
        (402, "see #395\n"),
        (405, "Part of #395abc\n"),
        (406, "Part of#395\n"),
        (407, "## Parent\n\n[#395](https://example.com/x)\n"),
        (408, "> Part of #395\n"),
        // The sub-issue link outranks the body line, as frontier.py reads it.
        (403, "Part of #395"),
    ]);
    let mut pages: Vec<Vec<serde_json::Value>> = serde_json::from_str(&others).unwrap();
    pages[0].push(serde_json::json!({"number": 404, "body": "Part of #395", "pull_request": {}}));
    let listed = serde_json::to_string(&pages).unwrap();
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_NEEDS_INFO_LIST", &listed), ("GH_PARENT_403", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("labels=needs-info"), "the listing was never read: {}", f.calls());
}

#[test]
fn spec_mode_refuses_when_the_needs_info_listing_cannot_be_read_2335() {
    let matching = needs_info_list(&[(397, "Part of #395")]);
    for extra in [
        vec![("GH_NEEDS_INFO_LIST_FAIL", "1")],
        vec![("GH_NEEDS_INFO_LIST", "")],
        vec![("GH_NEEDS_INFO_LIST", "[]")],
        vec![("GH_NEEDS_INFO_LIST", "[[{\"body\":\"Part of #395\"}]]")],
        vec![("GH_NEEDS_INFO_LIST", "[[{\"number\":397}]]")],
        vec![("GH_NEEDS_INFO_LIST", matching.as_str()), ("GH_PARENT_FAIL_397", "1")],
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&with(&default_scenario(), &[("GH_LABELS", SPEC)]), &extra);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "cannot read the slices' labels of #395"), "{extra:?}: {}", out_text(&out));
        assert_eq!(out.status.code(), Some(75), "{extra:?}: {}", out_text(&out));
    }
}

#[test]
fn a_ticket_whose_body_names_a_parent_with_no_sub_issue_link_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    for body in ["## Parent\n\n#500\n", "Part of [Spec: x](https://github.com/caneff/sudokumaker-custom-constraints/issues/500).\n"] {
        f.reset_home(true);
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "no sub-issue link"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_ticket_whose_body_names_a_parent_this_repo_cannot_place_is_refused_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    for body in ["Part of other/repo#5\n", "## Parent\n\nhttps://github.com/caneff/other/issues/5\n"] {
        f.reset_home(true);
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "no sub-issue link"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_ticket_that_only_quotes_a_parent_line_dispatches_as_a_lone_ticket_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", "> Part of #500\n")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_ticket_whose_body_says_its_parent_is_none_dispatches_as_a_lone_ticket() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", "## Parent\n\nNone\n\n## Blocked by\n\n- #12\n"), ("GH_ISSUE_12", "CLOSED\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
}

#[test]
fn an_integration_branch_deleted_on_origin_is_not_read_as_present() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let git = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(args).status().unwrap().success(), "git {args:?}");
    git(&["fetch", "-q", "origin"]);
    // Deleted on origin itself, as GitHub deletes a branch: this clone's
    // tracking ref survives until a fetch prunes it.
    let origin = origin_of(&f, "sudokumaker-custom-constraints");
    assert!(std::process::Command::new("git").arg("-C").arg(&origin).args(["update-ref", "-d", "refs/heads/spec-500"]).status().unwrap().success());
    assert_ne!(git_out(&repo, &["rev-parse", "--verify", "-q", "origin/spec-500"]), "", "fixture: the stale ref should still be here");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), git_out(&repo, &["rev-parse", "origin/main"]), "a deleted spec-500 was built on");
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
}

#[test]
fn the_integration_branch_push_never_overwrites_one_pushed_since_the_fetch() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let origin = origin_of(&f, name);
    // Another session's spec-395, one commit past origin/main, pushed in the
    // gap between this run's fetch and its push. Made in this clone so the
    // commit-identity guard can read it under --force: an object it cannot
    // read is refused by the guard, and the test would pass for that.
    let theirs = String::from_utf8(
        std::process::Command::new("git").arg("-C").arg(&repo).args(["commit-tree", "-m", "theirs", "-p", "origin/main", "origin/main^{tree}"]).output().unwrap().stdout,
    )
    .unwrap()
    .trim()
    .to_string();
    let before = format!("\"$REAL_GIT\" -C '{}' push -q origin {theirs}:refs/heads/spec-395", repo.display());
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3"), ("GIT_BEFORE_PUSH", &before)]);
    let out = f.dispatch_with_git_hang(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario, "no-call-hangs-1458");
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("pushing the integration branch failed"), "{text}");
    assert_eq!(git_out(&origin, &["rev-parse", "refs/heads/spec-395"]), theirs, "the push overwrote another session's spec-395");
}

#[test]
fn dispatch_records_the_sha_a_lone_ticket_branched_from_as_its_fork_point() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let origin_main = git_out(&repo, &["rev-parse", "origin/main"]);
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.forkpoint"]), origin_main, "{}", out_text(&out));
    assert!(!out_text(&out).contains("integration branch"), "a plain dispatch reports an integration branch: {}", out_text(&out));
}

#[test]
fn dispatch_records_the_sha_a_slice_branched_from_as_its_fork_point() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let landed = push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.forkpoint"]), landed, "{}", out_text(&out));
}

// ---- #1701: an explicit clump, open blockers, a confirmed brief, a spec-run cap

#[test]
fn several_numbers_without_clump_are_refused_and_nothing_is_claimed() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "421", "420"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "420", "--clump"), "{}", out_text(&out));
}

#[test]
fn clump_with_one_number_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "420"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "420", "--clump"), "{}", out_text(&out));
}

#[test]
fn clump_goes_only_with_plain_mode() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "--spec", "420"], &scenario);
    // The one-number refusal also says "--clump": only this wording is the spec guard's.
    assert!(refused(&out, &f.calls(), &repo, "420", "only goes with a plain dispatch"), "{}", out_text(&out));
}

const BLOCKED_BODY: &str = "Do the thing.\n\n## Blocked by\n\n- #77\n";

#[test]
fn a_ticket_whose_blocked_by_section_names_an_open_issue_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{}", out_text(&out));
    assert!(out_text(&out).contains("blocked"), "{}", out_text(&out));
}

#[test]
fn a_blocked_by_section_naming_only_closed_issues_dispatches() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "CLOSED\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_blocker_that_is_another_ticket_of_the_clump_is_not_a_refusal() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_396", "x\n\n## Blocked by\n\n- #395\n"), ("GH_BLOCKED_BY_396", "395")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "395", "396"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_open_native_blocker_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "88")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#88"), "{}", out_text(&out));
}

#[test]
fn a_native_blocker_read_that_fails_is_a_refusal_not_no_blockers() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blockers"), "{}", out_text(&out));
}

#[test]
fn a_blocker_that_cannot_be_read_is_a_refusal() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // No GH_ISSUE_77 row and the default trio would answer it: an empty row is the fake's "no issue".
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{}", out_text(&out));
}

#[test]
fn a_brief_that_never_reached_the_pane_fails_the_dispatch_without_release_commands() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_READ_EMPTY", "1"), ("LANE_BRIEF_POLL_MS", "5")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("did not arrive"), "{text}");
    // The agent is already working: a release line would unclaim a live worker.
    assert!(!text.contains("release the ticket"), "{text}");
    assert!(text.contains("may be running"), "{text}");
    assert_eq!(f.calls().lines().filter(|l| l.starts_with("herdr agent read")).count(), 5, "{}", f.calls());
}

#[test]
fn a_pane_read_that_fails_is_reported_as_unread_not_as_a_brief_that_did_not_arrive() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // The fake prints the brief on a failing read too: only the exit status says it failed.
    let scenario = with(&default_scenario(), &[("HERDR_READ_FAIL", "1"), ("LANE_BRIEF_POLL_MS", "5")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("could not read"), "{text}");
    assert!(!text.contains("did not arrive"), "{text}");
    assert!(!text.contains("release the ticket"), "{text}");
}

#[test]
fn a_confirmed_brief_reports_the_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().lines().any(|l| l.starts_with("herdr agent read")), "{}", f.calls());
}

fn spec_agents(k: usize) -> String {
    let rows: Vec<String> = (0..k).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"working"}}"#, 900 + i)).collect();
    format!("[{}]", rows.join(","))
}

fn spec_scenario() -> Vec<(&'static str, &'static str)> {
    with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent"), ("GH_SUBISSUES", "2")])
}

#[test]
fn a_spec_dispatch_past_the_live_spec_run_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&spec_agents(8));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "spec runs"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_spec_dispatch_under_the_cap_goes_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&spec_agents(7));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_done_spec_run_does_not_count_against_the_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows: Vec<String> = (0..8).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"done"}}"#, 900 + i)).collect();
    f.set_agents(&format!("[{}]", rows.join(",")));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_idle_spec_run_counts_against_the_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows: Vec<String> = (0..8).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"idle"}}"#, 900 + i)).collect();
    f.set_agents(&format!("[{}]", rows.join(",")));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "spec runs"), "{}", out_text(&out));
}

#[test]
fn a_plain_dispatch_ignores_the_spec_run_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&spec_agents(20));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_agent_listing_that_fails_refuses_a_spec_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&spec_scenario(), &[("HERDR_LIST_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "skills-ctl", "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "agent list"), "{}", out_text(&out));
}

// C8: a ticket whose body cannot be read cannot say what blocks it.
#[test]
fn a_non_documentation_ticket_whose_body_cannot_be_read_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "body to check its blockers"), "{}", out_text(&out));
}

// The blocked-by grammar is implement-spec/frontier.py's: each form it reads is a blocker here too.
#[test]
fn an_inline_blocked_by_line_names_a_blocker() {
    for body in ["Blocked by: #77\n\nDo it.\n", "**Blocked by:** #77\n\nDo it.\n"] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_fenced_or_quoted_blocked_by_is_not_a_declaration() {
    for body in ["```\n## Blocked by\n\n- #77\n```\n", "> ## Blocked by\n> - #77\n", "    ## Blocked by\n    - #77\n"] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(out.status.success(), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_hash_line_inside_a_fence_does_not_end_the_blocked_by_section() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let body = "## Blocked by\n\n```\n# a comment\n```\n\n- #77\n";
    let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{}", out_text(&out));
}

#[test]
fn a_ticket_declaring_its_blockers_twice_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let body = "Blocked by: #77\n\n## Blocked by\n\n- None\n";
    let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "CLOSED\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "more than once"), "{}", out_text(&out));
}

#[test]
fn an_open_blocker_in_another_repo_is_refused_by_its_full_name() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "caneff/elsewhere#395")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "caneff/elsewhere#395"), "{}", out_text(&out));
}

#[test]
fn the_native_blocker_read_pages_through_every_page() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let api = f.calls().lines().find(|l| l.starts_with("gh api")).unwrap_or_default().to_string();
    assert!(api.contains("--paginate"), "{api}");
}

// C2: a blocker that landed on the slice's integration branch is met though its issue stays open.
#[test]
fn a_slice_whose_blocker_landed_on_its_integration_branch_dispatches() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(
        &default_scenario(),
        &[
            ("GH_PARENT_396", "500"),
            ("GH_BODY_396", "## Blocked by\n\n- #395\n"),
            ("GH_ISSUE_395", "OPEN\tenhancement\t"),
            ("GH_BLOCKED_BY_396", "395"),
            ("GH_MERGED_BODIES", "What changed\n\nCloses #395\n"),
        ],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_slice_whose_blocker_has_not_landed_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(
        &default_scenario(),
        &[
            ("GH_PARENT_396", "500"),
            ("GH_BODY_396", "## Blocked by\n\n- #395\n"),
            ("GH_ISSUE_395", "OPEN\tenhancement\t"),
            ("GH_MERGED_BODIES", "Closes #12\n"),
        ],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "396", "#395"), "{}", out_text(&out));
}

#[test]
fn a_landed_list_that_cannot_be_read_refuses_a_slice() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_396", "500"), ("GH_MERGED_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "396", "landed"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(75), "{}", out_text(&out));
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

#[test]
fn a_repo_with_a_pre_commit_config_runs_its_hooks_from_the_foreign_slot_and_the_guard_still_runs() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let (path, code, log) = stub_pre_commit(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused over a pre-commit config: {}", out_text(&out));
    assert!(hooks_dir(&repo).join("pre-commit.foreign").exists() && hooks_dir(&repo).join("pre-push.foreign").exists());

    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);

    // A failing pre-commit hook blocks the commit.
    std::fs::write(&code, "1").unwrap();
    let blocked = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(!blocked.status.success(), "a failing pre-commit hook did not block the commit: {}", out_text(&blocked));
    assert!(String::from_utf8_lossy(&blocked.stderr).contains("stub pre-commit: a hook failed"), "{}", out_text(&blocked));

    // A passing one does not stand in for the guard: a foreign email is still refused.
    std::fs::write(&code, "0").unwrap();
    let bad = git_in(&wt, &path, &["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(!bad.status.success(), "{}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "refused for another reason: {}", out_text(&bad));
    let good = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(good.status.success(), "{}", out_text(&good));

    // The stage reaches pre-commit as an argument, and the push slot runs it
    // with the ref list git put on stdin.
    let push = git_in(&wt, &path, &["push", "origin", "HEAD:refs/heads/good"]);
    assert!(push.status.success(), "{}", out_text(&push));
    let log = std::fs::read_to_string(&log).unwrap();
    assert!(log.contains("--hook-type=pre-commit"), "{log}");
    assert!(log.contains("--hook-type=pre-push -- origin"), "pre-push did not get git's remote argument: {log}");
    assert!(log.contains("refs/heads/good"), "pre-push did not get the ref list: {log}");
    std::fs::write(&code, "1").unwrap();
    let blocked_push = git_in(&wt, &path, &["push", "origin", "HEAD:refs/heads/good2"]);
    assert!(!blocked_push.status.success(), "a failing pre-push hook did not block the push: {}", out_text(&blocked_push));
}

#[test]
fn without_pre_commit_on_path_the_foreign_hook_fails_and_names_the_tool() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    // A PATH with every system tool but `pre-commit`, so the result holds on a
    // box that has it installed.
    let bin = f.tmp.path().join("no-pc-bin");
    std::fs::create_dir_all(&bin).unwrap();
    for dir in ["/usr/bin", "/bin"] {
        for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
            let name = e.file_name();
            if name != "pre-commit" && !bin.join(&name).exists() {
                let _ = std::os::unix::fs::symlink(e.path(), bin.join(&name));
            }
        }
    }
    let path = bin.display().to_string();
    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);
    let blocked = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(!blocked.status.success(), "the commit passed with no pre-commit to run its hooks: {}", out_text(&blocked));
    assert!(String::from_utf8_lossy(&blocked.stderr).contains("'pre-commit' tool is not on PATH"), "{}", out_text(&blocked));
}

#[test]
fn pre_commits_own_script_in_a_slot_is_refused_with_the_fix_named() {
    for slot in ["pre-commit", "pre-push"] {
        let f = Fixture::new();
        let repo = dispatch_with_config(&f);
        let hook = hooks_dir(&repo).join(slot);
        std::fs::write(&hook, PRE_COMMIT_OWN_SCRIPT).unwrap();
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "pre-commit uninstall"), "{slot}: {}", out_text(&out));
        assert!(out_text(&out).contains("re-run"), "{slot}: the refusal does not say to re-run: {}", out_text(&out));
        assert_eq!(std::fs::read_to_string(&hook).unwrap(), PRE_COMMIT_OWN_SCRIPT, "{slot}: the refused install touched the slot");
    }
}

#[test]
fn guard_wrappers_moved_to_legacy_by_pre_commit_install_are_refused_with_the_fix_named() {
    // The state after a dispatch, then `pre-commit install`: pre-commit's
    // script owns the slot and the lane's wrapper sits at `<slot>.legacy`. The
    // slot here holds an unrelated hook, so only the `.legacy` check can refuse.
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let dir = hooks_dir(&repo);
    std::fs::write(dir.join("pre-commit.legacy"), "#!/bin/sh\n# lane commit-identity guard wrapper (#934)\nexec commit-identity-guard\n").unwrap();
    std::fs::write(dir.join("pre-commit"), "#!/bin/sh\nexit 0\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "pre-commit uninstall"), "{}", out_text(&out));
}

const STALE_LANE_WRAPPER: &str = "#!/bin/sh\n# lane commit-identity guard wrapper (#934, an earlier build)\nexec \"$(dirname \"$0\")/commit-identity-guard\"\n";

/// What `pre-commit install` leaves behind in a repo the lane dispatched before
/// #1641: its generated script at `<slot>.foreign`. `pre-commit uninstall`
/// cannot clear it, so the install supersedes it instead of refusing.
#[test]
fn pre_commits_script_left_at_the_foreign_name_is_replaced_by_the_runner() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let foreign = hooks_dir(&repo).join("pre-commit.foreign");
    std::fs::write(&foreign, PRE_COMMIT_OWN_SCRIPT).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(std::fs::read_to_string(&foreign).unwrap().contains("hook-impl"), "the foreign name still holds pre-commit's script");
}

/// A repo dispatched by an earlier build has its older lane wrapper in the
/// slot or at the foreign name; it is the lane's own, never "a hook of its own".
#[test]
fn an_earlier_lane_wrapper_in_the_slot_or_foreign_name_does_not_block_the_runner() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let dir = hooks_dir(&repo);
    std::fs::write(dir.join("pre-commit.foreign"), STALE_LANE_WRAPPER).unwrap();
    std::fs::write(dir.join("pre-commit"), STALE_LANE_WRAPPER).unwrap();
    std::fs::write(dir.join("pre-push"), STALE_LANE_WRAPPER).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    for slot in ["pre-commit", "pre-push"] {
        assert!(std::fs::read_to_string(dir.join(format!("{slot}.foreign"))).unwrap().contains("hook-impl"), "{slot}.foreign is not the runner");
    }
    let (path, _, _) = stub_pre_commit(&f);
    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);
    let bad = git_in(&wt, &path, &["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "{}", out_text(&bad));
}

#[test]
fn a_users_own_hook_in_a_slot_of_a_repo_with_a_config_is_refused_and_nothing_is_half_installed() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let dir = hooks_dir(&repo);
    let mine = "#!/bin/sh\nexit 0\n";
    std::fs::write(dir.join("pre-push"), mine).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "pre-push"), "{}", out_text(&out));
    assert!(out_text(&out).contains("already holds a hook of its own"), "{}", out_text(&out));
    assert_eq!(std::fs::read_to_string(dir.join("pre-push")).unwrap(), mine, "the user's hook was touched");
    assert!(!dir.join("pre-commit.foreign").exists(), "pre-commit was installed before pre-push refused");
}

#[test]
fn a_second_dispatch_into_a_repo_with_a_config_is_unchanged_and_a_dropped_config_removes_the_runner() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let first = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(first.status.success(), "{}", out_text(&first));
    let dir = hooks_dir(&repo);
    let before = (std::fs::read(dir.join("pre-commit")).unwrap(), std::fs::read(dir.join("pre-commit.foreign")).unwrap());
    let second = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(second.status.success(), "a repeat dispatch refused: {}", out_text(&second));
    assert_eq!(before, (std::fs::read(dir.join("pre-commit")).unwrap(), std::fs::read(dir.join("pre-commit.foreign")).unwrap()));
    std::fs::remove_file(repo.join(".pre-commit-config.yaml")).unwrap();
    let third = f.dispatch(&["--repo", repo.to_str().unwrap(), "397"], &default_scenario());
    assert!(third.status.success(), "{}", out_text(&third));
    assert!(!dir.join("pre-commit.foreign").exists() && !dir.join("pre-push.foreign").exists(), "the runner outlived the config");
}

/// The primary checkout sits on an older branch without the config, while the
/// base a worktree is cut from has it: the runner is still installed.
#[test]
fn a_config_only_on_origin_main_still_gets_the_runner() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let git = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(args).status().unwrap().success(), "{args:?}");
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::write(repo.join(".pre-commit-config.yaml"), PRE_COMMIT_CONFIG).unwrap();
    git(&["add", ".pre-commit-config.yaml"]);
    git(&["commit", "-qm", "config"]);
    git(&["push", "-q", "origin", "main"]);
    git(&["reset", "-q", "--hard", "HEAD~1"]);
    assert!(!repo.join(".pre-commit-config.yaml").exists());
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(hooks_dir(&repo).join("pre-commit.foreign").exists(), "no runner for a config that is on origin/main");
}

#[test]
fn a_repo_without_a_pre_commit_config_gets_no_pre_commit_runner() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!hooks_dir(&repo).join("pre-commit.foreign").exists(), "a repo with no config got a foreign hook");
    assert!(!hooks_dir(&repo).join("pre-push.foreign").exists());
}

/// The same flow against the real pre-commit (through `uvx`, which needs the
/// network), since the stub above only proves what the runner passes it. Run
/// with `cargo test -- --ignored real_pre_commit`.
#[test]
#[ignore = "needs uvx and the network"]
fn real_pre_commit_runs_a_failing_hook_on_commit_and_push_with_no_migration_mode_error() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let local = "repos:\n  - repo: local\n    hooks:\n      - id: always-fails\n        name: always-fails\n        entry: 'sh -c \"echo REAL-HOOK-RAN >&2; exit 1\"'\n        language: system\n        pass_filenames: false\n        always_run: true\n        stages: [pre-commit, pre-push]\n";
    // Tracked on origin, as a real repo's config is: the worktree is cut from it.
    let git = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(args).status().unwrap().success(), "{args:?}");
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::write(repo.join(".pre-commit-config.yaml"), local).unwrap();
    git(&["add", ".pre-commit-config.yaml"]);
    git(&["commit", "-qm", "config"]);
    git(&["push", "-q", "origin", "main"]);
    let shim = f.tmp.path().join("real-pc");
    std::fs::create_dir_all(&shim).unwrap();
    std::fs::write(shim.join("pre-commit"), "#!/bin/sh\nexec uvx pre-commit \"$@\"\n").unwrap();
    std::fs::set_permissions(shim.join("pre-commit"), std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    let path = format!("{}:{}:{}", shim.display(), std::env::var("HOME").map(|h| format!("{h}/.local/bin")).unwrap(), std::env::var("PATH").unwrap());
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);
    let blocked = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(!blocked.status.success() && out_text(&blocked).contains("REAL-HOOK-RAN"), "{}", out_text(&blocked));
    // pre-commit's pre-push stage only runs for commits the remote lacks.
    assert!(git_in(&wt, &path, &["commit", "-qm", "x", "--no-verify"]).status.success());
    let blocked_push = git_in(&wt, &path, &["push", "origin", "HEAD:refs/heads/p"]);
    let err = out_text(&blocked_push);
    assert!(!blocked_push.status.success() && err.contains("REAL-HOOK-RAN") && !err.contains("migration mode"), "{err}");
}

#[test]
fn spec_mode_on_a_claimed_spec_names_the_in_progress_label_and_the_open_integration_pr_2142() {
    // A spec run that has claimed the spec carries in-progress and no ready
    // label; the refusal must say so, not "not labelled ready-for-agent".
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_pr_status("spec-395", "121 OPEN");
    let pr_status = f.pr_status_dir();
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("GH_PR_STATUS", pr_status.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    let text = out_text(&out);
    assert!(refused(&out, &f.calls(), &repo, "395", "labelled in-progress"), "{text}");
    assert!(text.contains("PR #121"), "{text}");
    assert!(!text.contains("not labelled ready"), "{text}");
}

#[test]
fn a_claimed_spec_with_no_integration_pr_says_so_2142() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let pr_status = f.pr_status_dir();
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("GH_PR_STATUS", pr_status.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "no open integration PR"), "{}", out_text(&out));
}

#[test]
fn a_plain_in_progress_refusal_looks_up_no_pr_2142() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "labelled in-progress"), "{}", out_text(&out));
    assert!(!f.calls().contains("pr list"), "{}", f.calls());
}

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

#[test]
fn resume_starts_a_controller_in_the_kept_spec_workspace_and_claims_nothing_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = keep_spec_workspace(&repo);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3", "--resume"], &scenario);
    let text = out_text(&out);
    assert!(out.status.success(), "{text}");
    let calls = f.calls();
    assert!(!calls.contains("issue edit"), "a resume claimed or released: {calls}");
    assert!(!calls.contains("worktree add"), "{calls}");
    assert!(calls.contains(&format!("herdr worktree open --cwd {} --path {}", repo.display(), wt.display())), "{calls}");
    let prompt = calls.lines().find(|l| l.starts_with("herdr agent prompt")).expect("no prompt");
    assert!(prompt.contains("/implement-spec 395 --slots 3 --controller \"skills-ctl\" -- Resumed run:"), "{prompt}");
    assert!(prompt.contains("implement-spec/SKILL.md § Open the run"), "{prompt}");
    assert!(text.contains("resumed in its kept workspace"), "{text}");
}

#[test]
fn resume_refuses_a_spec_with_no_kept_workspace_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "no kept workspace to resume"), "{}", out_text(&out));
}

#[test]
fn resume_refuses_a_spec_that_is_not_claimed_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    keep_spec_workspace(&repo);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success() && text.contains("not a claimed spec"), "{text}");
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn resume_without_spec_is_refused_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395", "--resume"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "--resume only goes with --spec"), "{}", out_text(&out));
}

#[test]
fn a_resume_whose_brief_stalls_keeps_the_claim_2131() {
    // The spec was claimed by the run being resumed: a failed resume must
    // never remove its in-progress label.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    keep_spec_workspace(&repo);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("HERDR_STALL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

fn with_fast_retry<'a>(base: &[(&'a str, &'a str)]) -> Vec<(&'a str, &'a str)> {
    with(base, &[("LANE_READ_RETRY_PAUSE_MS", "10")])
}

#[test]
fn a_body_read_that_fails_once_is_retried_and_the_dispatch_goes_ahead_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with_fast_retry(&with(&default_scenario(), &[("GH_BODY_FLAKY_395", "2")]));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let reads = f.calls().lines().filter(|l| l.starts_with("gh issue view 395") && l.contains("--json body")).count();
    assert_eq!(reads, 3, "{}", f.calls());
}

#[test]
fn a_body_read_that_keeps_failing_refuses_with_its_reason_and_the_failed_read_exit_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with_fast_retry(&with(&default_scenario(), &[("GH_BODY_FLAKY_395", "9")]));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert_eq!(out.status.code(), Some(75), "{text}");
    assert!(text.contains("could not read #395's body to check its blockers: "), "{text}");
    assert!(text.contains("TLS handshake timeout"), "the refusal does not say why: {text}");
    assert!(text.contains("after 3 tries"), "{text}");
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn an_answer_refusal_keeps_exit_1_not_the_failed_read_exit_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert_eq!(out.status.code(), Some(1), "{}", out_text(&out));
}

#[test]
fn a_native_blocker_read_that_fails_exits_as_a_failed_read_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "could not read #395's blockers"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(75), "{}", out_text(&out));
}

#[test]
fn a_named_blocker_that_cannot_be_read_exits_as_a_failed_read_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", "## Blocked by\n\n- #500\n"), ("GH_ISSUE_500", "")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blocker #500, which could not be read"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(75), "{}", out_text(&out));
}

#[test]
fn a_blocked_ticket_is_an_answer_and_keeps_exit_1_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blocked by open #500"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(1), "{}", out_text(&out));
}

// #2152: one shared cap on live implement sessions, spec runs and workers alike.

/// `spec` spec runs and `workers` implement workers of `repo`, all `working`.
fn sessions_of(repo: &str, spec: usize, workers: usize) -> String {
    let specs = (0..spec).map(|i| format!("{repo}-spec-{}", 900 + i));
    let plain = (0..workers).map(|i| format!("{repo}-{}", 700 + i));
    let rows: Vec<String> = specs.chain(plain).map(|n| format!(r#"{{"name":"{n}","agent_status":"working"}}"#)).collect();
    format!("[{}]", rows.join(","))
}

#[test]
fn a_plain_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 5, 23));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28; dispatch again when one lands"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_slice_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    f.set_agents(&sessions_of("other", 5, 23));
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_spec_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 2, 26));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_dispatch_below_the_session_cap_goes_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 5, 22));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn done_agents_and_agents_that_are_no_implement_session_do_not_count() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let agents = r#"[{"name":"other-1","agent_status":"done"},{"name":"other-spec-2","agent_status":"done"},{"name":"skills-ctl","agent_status":"working"},{"agent":"claude","agent_status":"working"},{"name":"other-3","agent_status":"idle"}]"#;
    f.set_agents(agents);
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "2")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_session_cap_that_is_not_a_number_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "lots")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "IMPLEMENT_SESSION_CAP"), "{}", out_text(&out));
}

#[test]
fn an_agent_listing_that_fails_refuses_a_plain_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_LIST_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "skills-ctl", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "live implement sessions cannot be counted"), "{}", out_text(&out));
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

#[test]
fn a_dispatch_still_starting_counts_against_the_session_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 0, 1));
    let mut holder = hold_slot(&f, "elsewhere-12");
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "2")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let _ = holder.kill();
    let _ = holder.wait();
    assert!(refused(&out, &f.calls(), &repo, "395", "2 implement sessions are live"), "{}", out_text(&out));
}

#[test]
fn a_dead_dispatchs_slot_file_is_not_counted_and_a_dispatch_leaves_none() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let dir = f.home().join(".implement-dispatch-slots");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("elsewhere-12"), "").unwrap();
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 0);
}

// #2212: a repo's declared worker cap.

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

#[test]
fn a_worker_past_the_repos_declared_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(&sessions_of("sudokupad-scripts", 0, 2));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "2 sudokupad-scripts workers are live, at the cap of 2 that docs/agents/dispatch.md declares; dispatch again when one lands"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn spec_runs_and_other_repos_workers_do_not_count_against_a_declared_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(r#"[{"name":"sudokupad-scripts-700","agent_status":"working"},{"name":"sudokupad-scripts-spec-701","agent_status":"working"},{"name":"sudokupad-art-702","agent_status":"working"},{"name":"sudokupad-scripts-703","agent_status":"done"}]"#);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_long_repo_names_workers_are_counted_under_their_cut_agent_names() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    declare_cap(&repo, DECLARED);
    // 32 characters with the `-700` suffix, as dispatch cuts them.
    f.set_agents(&sessions_of("sudokumaker-custom-constrain", 0, 2));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "at the cap of 2"), "{}", out_text(&out));
}

#[test]
fn a_declared_cap_that_cannot_be_read_refuses() {
    for text in [
        "- **Dispatch cap**: six workers at most.\n",
        "- **Dispatch cap**: at most 6 workers.\n- **Dispatch cap**: at most 7 workers.\n",
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokupad-scripts", "main");
        declare_cap(&repo, text);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "Dispatch cap"), "{text:?}: {}", out_text(&out));
    }
}

#[test]
fn await_slot_returns_once_a_slot_is_free() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(&sessions_of("sudokupad-scripts", 0, 2));
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20")]);
    let started = std::time::Instant::now();
    let out = std::thread::scope(|s| {
        let waiter = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario));
        std::thread::sleep(std::time::Duration::from_millis(700));
        assert!(!waiter.is_finished(), "returned while the repo's cap was reached");
        f.set_agents(&sessions_of("sudokupad-scripts", 0, 1));
        waiter.join().unwrap()
    });
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(started.elapsed() >= std::time::Duration::from_millis(700));
    assert!(!f.calls().contains("issue "), "{}", f.calls());
}

#[test]
fn await_slot_for_a_spec_run_ignores_the_worker_cap_and_a_failed_listing_is_no_slot() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(&sessions_of("sudokupad-scripts", 0, 2));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let scenario = with(&default_scenario(), &[("HERDR_LIST_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("cannot be counted"), "{}", out_text(&out));
}

#[test]
fn await_slot_for_a_spec_run_waits_at_the_spec_run_cap_and_gives_up_at_its_bound() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    f.set_agents(&spec_agents(8));
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20"), ("LANE_SLOT_WAIT_MS", "300")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &scenario);
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
    assert!(out_text(&out).contains("still no room after"), "{}", out_text(&out));
    assert!(out_text(&out).contains("8 spec runs are live"), "{}", out_text(&out));
    // A worker is not bound by the spec-run cap.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn await_slot_refuses_arguments_it_would_ignore() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    let r = repo.to_str().unwrap();
    for extra in [&["395"][..], &["--model", "opus"], &["--controller", "x"], &["--run", "x"], &["--slots", "2"], &["--clump"], &["--resume"], &["--spec", "x"]] {
        let args: Vec<&str> = ["--repo", r, "--await-slot"].iter().chain(extra).copied().collect();
        let out = f.dispatch(&args, &default_scenario());
        assert_eq!(out.status.code(), Some(1), "{extra:?}: {}", out_text(&out));
        assert!(out_text(&out).contains("--await-slot takes only"), "{extra:?}: {}", out_text(&out));
    }
}

// C4: the dispatch's own slot, held while it is still starting, and the lock
// it counts under.
#[test]
fn a_running_dispatch_holds_its_slot_until_its_agent_starts() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let slow = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "1"), ("LANE_SEED_TRUST_DELAY_MS", "3000")]);
    let second = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "1")]);
    let slot = f.home().join(".implement-dispatch-slots/sudokumaker-custom-constrain-395");
    std::thread::scope(|s| {
        let first = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &slow));
        let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
        while !slot.exists() {
            assert!(std::time::Instant::now() < until, "the first dispatch took no slot");
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &second);
        assert!(out_text(&out).contains("1 implement sessions are live"), "{}", out_text(&out));
        assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
        let first = first.join().unwrap();
        assert!(first.status.success(), "{}", out_text(&first));
    });
}

#[test]
fn a_dispatch_counts_sessions_only_under_the_box_wide_cap_lock() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let mut holder = std::process::Command::new("flock").arg(f.home().join(".implement-dispatch-cap.lock")).args(["sleep", "5"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    let scenario = with(&default_scenario(), &[("LANE_CLAIM_LOCK_WAIT_MS", "200")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let _ = holder.kill();
    let _ = holder.wait();
    assert!(refused(&out, &f.calls(), &repo, "395", ".implement-dispatch-cap.lock"), "{}", out_text(&out));
}

// #2364: a ruling recorded in the run file waives one ticket's open-blocker hold.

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

#[test]
fn an_open_blocker_waiver_in_the_run_file_dispatches_past_the_blocker() {
    let (f, out, _) = blocked_dispatch(r#"[{"ticket":395,"hold":"open-blocker","reason":"build on the stub"}]"#, true);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("waived: #395 dispatched past open #77 (build on the stub)"), "{}", out_text(&out));
    assert!(prompt_line(&f).contains("#395 is dispatched ahead of open #77 by ruling: build on the stub."), "{}", prompt_line(&f));
}

#[test]
fn a_waiver_for_another_ticket_hold_or_no_run_leaves_the_blocker_refusal() {
    for (waivers, run) in [
        (r#"[{"ticket":396,"hold":"open-blocker","reason":"x"}]"#, true),
        (r#"[{"ticket":395,"hold":"shared-file","reason":"x"}]"#, true),
        (r#"[{"ticket":395,"hold":"open-blocker","reason":"x"}]"#, false),
        ("[]", true),
    ] {
        let (f, out, repo) = blocked_dispatch(waivers, run);
        assert!(refused(&out, &f.calls(), &repo, "395", "blocked by open #77"), "{waivers} {run}: {}", out_text(&out));
    }
}

#[test]
fn a_waiver_list_that_cannot_be_read_is_a_refusal_that_says_so() {
    for waivers in [
        r#"{"ticket":395}"#,
        r#"[{"ticket":"395","hold":"open-blocker","reason":"x"}]"#,
        r#"[{"ticket":395,"hold":"open-blocker","reason":"a\nb"}]"#,
    ] {
        let (f, out, repo) = blocked_dispatch(waivers, true);
        assert!(refused(&out, &f.calls(), &repo, "395", "waivers"), "{waivers}: {}", out_text(&out));
    }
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

#[test]
fn subagent_mode_refuses_a_relative_hooks_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".githooks"), &repo);
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1", "395"], &default_scenario());
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("a subagent's worktree would not run the commit-identity guard"), "{}", out_text(&out));
}

/// The slice prompt `--subagent` prints: the report's last line.
fn printed_prompt(out: &std::process::Output) -> String {
    support::stdout(out).lines().last().unwrap_or("").to_string()
}

#[test]
fn subagent_mode_claims_records_the_base_and_prints_the_slice_prompt() {
    let (f, repo, out) = subagent_slice(&[], &["--run", "run-1", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(
        calls.contains("issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress --add-assignee @me"),
        "not claimed as pane mode claims: {calls}"
    );
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "spec-500");
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 --tier heavy --controller subagent --run run-1 -- Slice of spec #500: "), "{prompt}");
    assert!(prompt.contains("selector_check.py command --root . --slice --base origin/spec-500"), "no slice note: {prompt}");
    assert!(prompt.contains("git switch -c implement-395 origin/spec-500"), "{prompt}");
}

#[test]
fn subagent_mode_makes_no_worktree_branch_or_pane() {
    let (f, repo, out) = subagent_slice(&[], &["--run", "run-1", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
    assert_eq!(git_out(&repo, &["rev-parse", "--verify", "-q", "refs/heads/implement-395"]), "");
    // The reflog's oldest entry is the fork point once the slice switches in;
    // a sha recorded now would be a guess at where it will start.
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.forkpoint"]), "");
    let calls = f.calls();
    for banned in ["herdr worktree", "herdr pane", "herdr agent start", "herdr agent prompt"] {
        assert!(!calls.contains(banned), "{banned}: {calls}");
    }
}

#[test]
fn subagent_mode_ignores_the_worktree_claude_code_makes_for_it() {
    // The subagent's worktree is `.claude/worktrees/agent-<id>`, made by
    // Claude Code after the prep: the prep is the last chance to ignore it.
    let (_f, repo, out) = subagent_slice(&[], &["--run", "run-1", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    std::fs::create_dir_all(repo.join(".claude/worktrees/agent-a1b2")).unwrap();
    std::fs::write(repo.join(".claude/worktrees/agent-a1b2/f"), "x").unwrap();
    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "", "the subagent's worktree shows in git status");
}

#[test]
fn subagent_mode_reports_a_stripped_documentation_label() {
    let (_f, _repo, out) = subagent_slice(
        &[("GH_LABELS", "documentation,ready-for-agent"), ("GH_BODY", "Reword the step in `multi-axis-code-review/SKILL.md` § 6.")],
        &["--run", "run-1", "395"],
    );
    assert!(out.status.success(), "{}", out_text(&out));
    let prepared = support::stdout(&out).lines().find(|l| l.starts_with("prepared ")).unwrap_or("").to_string();
    assert!(
        prepared.contains("documentation label stripped: #395 names multi-axis-code-review/SKILL.md"),
        "{prepared}"
    );
}

#[test]
fn subagent_mode_carries_the_clump_and_chris_merges() {
    let (_f, _repo, out) = subagent_slice(&[("GH_LABELS", "ready-for-human")], &["--run", "run-1", "--clump", "396", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 396 --tier heavy --controller subagent --chris-merges --run run-1 -- Slice of spec #500"), "{prompt}");
    assert!(prompt.contains("-- Clump: "), "{prompt}");
}

#[test]
fn subagent_mode_refuses_a_ticket_that_is_no_slice_before_the_claim() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1", "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "--subagent dispatches only a slice"), "{}", out_text(&out));
}

#[test]
fn subagent_mode_refuses_the_flags_that_cannot_go_with_it() {
    for (args, want) in [
        (vec!["395"], "--subagent needs --run"),
        (vec!["--run", "run-1", "--controller", "x", "395"], "--subagent takes no --controller"),
        (vec!["--spec", "395"], "--subagent only goes with a plain dispatch"),
        (vec!["--await-slot"], "--await-slot takes only"),
    ] {
        let (f, repo, out) = subagent_slice(&[], &args);
        assert!(refused(&out, &f.calls(), &repo, "395", want), "{args:?}: {}", out_text(&out));
    }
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

#[test]
fn branch_only_creates_the_integration_branch_at_origin_defaults_head_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let out = branch_only(&f, &repo, &[]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(origin_spec_head(&f), git_out(&origin_of(&f, BRANCH_REPO), &["rev-parse", "refs/heads/main"]));
    assert_eq!(support::stdout(&out).trim(), "integration branch: spec-395 (created)");
    assert_started_nothing(&f, &repo);
}

#[test]
fn branch_only_reuses_a_branch_ahead_of_the_default_without_moving_it_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let landed = push_integration_branch(&repo, "spec-395");
    // A run already claimed the spec: the step still answers.
    let out = branch_only(&f, &repo, &[("GH_LABELS", "spec,in-progress")]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(origin_spec_head(&f), landed, "the integration branch moved");
    assert_eq!(support::stdout(&out).trim(), "integration branch: spec-395 (reused)");
    assert_started_nothing(&f, &repo);
}

#[test]
fn branch_only_on_a_one_slice_spec_creates_no_integration_branch_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let out = branch_only(&f, &repo, &[("GH_SUBISSUES_395", "1")]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(origin_spec_head(&f), "");
    assert_eq!(support::stdout(&out).trim(), "integration branch: none (1 slice)");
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

#[test]
fn branch_only_refuses_a_closed_issue_2363() {
    branch_only_refuses(&[("GH_STATE", "CLOSED")], "#395 is not an open issue");
}

#[test]
fn branch_only_refuses_an_issue_without_the_spec_label_2363() {
    branch_only_refuses(&[("GH_LABELS", "ready-for-agent")], "#395 is not labelled spec");
}

#[test]
fn branch_only_refuses_a_spec_with_no_slices_2363() {
    branch_only_refuses(&[("GH_SUBISSUES_395", "0")], "#395 has no sub-issues");
}

#[test]
fn branch_only_exits_non_zero_on_a_failed_push_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let hook = origin_of(&f, BRANCH_REPO).join("hooks/pre-receive");
    std::fs::write(&hook, "#!/bin/sh\necho the origin says no >&2\nexit 1\n").unwrap();
    std::fs::set_permissions(&hook, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    let out = branch_only(&f, &repo, &[]);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("pushing the integration branch failed") && text.contains("the origin says no"), "{text}");
    assert!(!text.contains("(created)"), "{text}");
    assert_eq!(origin_spec_head(&f), "");
}

#[test]
fn branch_only_takes_only_a_spec_and_a_repo_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let r = repo.to_str().unwrap();
    for args in [
        vec!["--repo", r, "--branch-only", "395"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--slots", "3"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--resume"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--model", "opus"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--await-slot"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--controller", "c"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--run", "r1"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--clump"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--subagent"],
        vec!["--repo", r, "--spec", "39x", "--branch-only"],
        vec!["--repo", r, "--spec", "", "--branch-only"],
    ] {
        let out = f.dispatch(&args, &default_scenario());
        assert!(!out.status.success() && out_text(&out).contains("--branch-only takes only"), "{args:?}: {}", out_text(&out));
    }
}

#[test]
fn help_names_the_branch_only_step_2363() {
    let f = Fixture::new();
    let out = f.dispatch(&["--help"], &default_scenario());
    assert!(out_text(&out).contains("--spec <n> --branch-only"), "{}", out_text(&out));
}
