//! Tests: a subagent worker is read from, and settled in, the run file; and
//! its own `worktree-agent-<id>` branch goes with it.

use super::*;

const RUNFILE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../implement-spec/runfile.py");

fn runfile(c: &Cleanup, args: &[&str]) -> String {
    let mut cmd = std::process::Command::new("python3");
    cmd.arg(RUNFILE).args(args).env("SPEC_RUN_CACHE_DIR", c.home().join(".cache/spec-run")).env("HOME", c.home());
    let out = support::cleanup::output(&mut cmd).unwrap();
    assert!(out.status.success(), "runfile.py {args:?}: {}", String::from_utf8_lossy(&out.stderr));
    String::from_utf8_lossy(&out.stdout).into_owned()
}

/// A plain (non-slice) worker `implement-<n>` in a worktree, squash-merged
/// into main, registered as a subagent clump of run `plain-<n>`.
fn plain_worker(c: &Cleanup, rel: &str, n: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let (d, b) = (s(&r), format!("implement-{n}"));
    c.git_ok(&["-C", d, "checkout", "-q", "-b", &b, "main"]);
    std::fs::write(r.join(format!("g{n}")), "work\n").unwrap();
    c.git_ok(&["-C", d, "add", "."]);
    c.git_ok(&["-C", d, "commit", "-qm", &b]);
    c.git_ok(&["-C", d, "push", "-q", "-u", "origin", &b]);
    c.git_ok(&["-C", d, "checkout", "-q", "main"]);
    let wt = r.join(".claude/worktrees/agent-a1b2");
    c.worktree_add(&r, &[s(&wt), &b]);
    let run = format!("plain-{n}");
    runfile(c, &["start", &run, "--repo", d]);
    runfile(c, &["clump", &run, "--tickets", n, "--workspace", s(&wt), "--agent", "a1b2"]);
    c.squash_into(&r, &b, "main");
    (r, wt)
}

fn run_json(c: &Cleanup, n: &str) -> serde_json::Value {
    let t = std::fs::read_to_string(c.home().join(format!(".cache/spec-run/plain-{n}.json"))).unwrap();
    serde_json::from_str(&t).unwrap()
}

const ENV: [(&str, &str); 3] = [("MERGE_CLEANUP_RUNFILE", RUNFILE), ("GH_STATE", "CLOSED"), ("GH_LABELS", "")];

#[test]
fn a_merged_plain_worker_is_removed_and_its_clump_lands_at_the_squash_commit() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w1", "61");
    runfile(&c, &["pr-up", "plain-61", "--clump", "61", "--pr", "7"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-61"], &ENV);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-61"), "{}", run.text());
    let squash = c.git_out(&["-C", s(&r), "log", "-1", "--format=%H", "--grep=(#7)", "origin/main"]);
    assert!(!squash.is_empty(), "{}", run.text());
    assert_eq!(run_json(&c, "61")["clumps"][0]["landed"], squash, "{}", run.text());
}

#[test]
fn a_plain_worker_the_run_file_shows_working_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w2", "62");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-62"], &ENV);
    assert!(!run.ok && run.stderr.contains("a live session is in it: run plain-62 clump #62"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-62"), "{}", run.text());
    assert!(run_json(&c, "62")["clumps"][0]["landed"].is_null());
}

#[test]
fn a_light_worker_that_recorded_its_landing_is_cleaned_up() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w5", "65");
    let tip = c.git_out(&["-C", s(&r), "log", "-1", "--format=%H", "origin/main"]);
    runfile(&c, &["land", "plain-65", "--clump", "65", "--sha", &tip]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-65"], &ENV);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "implement-65"), "{}", run.text());
    assert_eq!(run_json(&c, "65")["clumps"][0]["landed"], tip, "{}", run.text());
}

#[test]
fn a_dry_run_leaves_the_clump_unsettled() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w3", "63");
    runfile(&c, &["pr-up", "plain-63", "--clump", "63", "--pr", "7"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-63", "--dry-run"], &ENV);
    assert!(run.ok && wt.is_dir(), "{}", run.text());
    assert!(run_json(&c, "63")["clumps"][0]["landed"].is_null(), "{}", run.text());
}

#[test]
fn a_clump_that_cannot_be_settled_fails_the_run_and_names_the_command() {
    let c = Cleanup::new();
    let (r, _wt) = plain_worker(&c, "w4", "64");
    runfile(&c, &["pr-up", "plain-64", "--clump", "64", "--pr", "7"]);
    let env = [("MERGE_CLEANUP_RUNFILE", "/nonexistent.py"), ("GH_STATE", "CLOSED"), ("GH_LABELS", "")];
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-64"], &env);
    assert!(!run.ok && run.stderr.contains("could not settle clump #64 in run plain-64"), "{}", run.text());
}

/// `worktree-agent-a1b2`, as Claude Code makes it, at origin/main.
fn agent_branch(c: &Cleanup, r: &std::path::Path) {
    c.git_ok(&["-C", s(r), "branch", "worktree-agent-a1b2", "origin/main"]);
}

#[test]
fn the_subagents_own_branch_goes_with_it_and_its_tip_is_recorded() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w5", "65");
    runfile(&c, &["pr-up", "plain-65", "--clump", "65", "--pr", "7"]);
    agent_branch(&c, &r);
    let tip = c.rev(&r, "worktree-agent-a1b2");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-65"], &ENV);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "worktree-agent-a1b2"), "{}", run.text());
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);
    assert_eq!(c.rev(&r, &format!("refs/deleted/worktree-agent-a1b2@{short}")), tip, "{}", run.text());
}

#[test]
fn a_subagent_branch_with_commits_not_on_the_base_is_refused_and_named() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w6", "66");
    runfile(&c, &["pr-up", "plain-66", "--clump", "66", "--pr", "7"]);
    agent_branch(&c, &r);
    let other = r.join(".claude/worktrees/scratch");
    c.worktree_add(&r, &[s(&other), "worktree-agent-a1b2"]);
    std::fs::write(other.join("extra"), "x\n").unwrap();
    c.git_ok(&["-C", s(&other), "add", "extra"]);
    c.git_ok(&["-C", s(&other), "commit", "-qm", "extra"]);
    c.git_ok(&["-C", s(&r), "worktree", "remove", "--force", s(&other)]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-66"], &ENV);
    assert!(!run.ok && run.stderr.contains("refusing to delete worktree-agent-a1b2 — it holds 1 commit(s) not on origin/main"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-66") && c.has_branch(&r, "worktree-agent-a1b2"), "{}", run.text());
}

#[test]
fn a_run_file_that_cannot_be_read_refuses_the_removal_and_names_it() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w7", "67");
    runfile(&c, &["pr-up", "plain-67", "--clump", "67", "--pr", "7"]);
    std::fs::write(c.home().join(".cache/spec-run/broken.json"), "{not json").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-67"], &ENV);
    assert!(!run.ok && run.stderr.contains("refusing to remove") && run.stderr.contains("broken.json"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-67"), "{}", run.text());
}

#[test]
fn a_clump_recorded_before_kind_is_read_as_the_subagent_its_workspace_names() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w8", "68");
    edit_run(&c, "68", |cl| {
        cl.as_object_mut().unwrap().remove("kind");
    });
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-68"], &ENV);
    assert!(!run.ok && run.stderr.contains("a live session is in it: run plain-68 clump #68"), "{}", run.text());
    assert!(wt.is_dir(), "{}", run.text());
}

#[test]
fn a_fetch_that_fails_is_named_when_no_squash_commit_is_found() {
    let c = Cleanup::new();
    let (r, _wt) = plain_worker(&c, "w9", "69");
    runfile(&c, &["pr-up", "plain-69", "--clump", "69", "--pr", "7"]);
    // The local origin/main from before the squash, and an origin no fetch
    // can reach.
    c.git_ok(&["-C", s(&r), "update-ref", "refs/remotes/origin/main", "origin/main~1"]);
    c.git_ok(&["-C", s(&r), "remote", "set-url", "origin", "/nonexistent/github.com/caneff/origin.git"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-69"], &ENV);
    assert!(!run.ok && run.stderr.contains("git fetch origin failed, so its squash commit could not be looked for"), "{}", run.text());
}

#[test]
fn a_merged_slice_workers_clump_lands_at_the_squash_commit_on_its_spec_branch() {
    // #3034: the spec base lives in the branch's config, which goes with the
    // branch, so settling must not read it after the delete.
    let c = Cleanup::new();
    let r = c.mkfixture("w9");
    c.mk_slice_branch(&r, "69", "900");
    let d = s(&r);
    c.git_ok(&["-C", d, "checkout", "-q", "main"]);
    let wt = r.join(".claude/worktrees/agent-a1b2");
    c.worktree_add(&r, &[s(&wt), "implement-69"]);
    runfile(&c, &["start", "plain-69", "--repo", d]);
    runfile(&c, &["clump", "plain-69", "--tickets", "69", "--workspace", s(&wt), "--agent", "a1b2"]);
    runfile(&c, &["pr-up", "plain-69", "--clump", "69", "--pr", "7"]);
    c.squash_into(&r, "implement-69", "spec-900");
    let run = c.mc(Tools::Full, &["--repo", d, "--unlock-agent", "a1b2", "implement-69"], &ENV);
    assert!(run.ok, "{}", run.text());
    let squash = c.git_out(&["-C", d, "log", "-1", "--format=%H", "--grep=(#7)", "origin/spec-900"]);
    assert!(!squash.is_empty(), "{}", run.text());
    assert_eq!(run_json(&c, "69")["clumps"][0]["landed"], squash, "{}", run.text());
}

fn edit_run(c: &Cleanup, n: &str, f: impl FnOnce(&mut serde_json::Value)) {
    let path = c.home().join(format!(".cache/spec-run/plain-{n}.json"));
    let mut run: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
    f(&mut run["clumps"][0]);
    std::fs::write(&path, run.to_string()).unwrap();
}

#[test]
fn a_misspelled_kind_refuses_the_removal_instead_of_reading_as_no_subagent() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w9", "69");
    edit_run(&c, "69", |cl| cl["kind"] = "Subagent".into());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-69"], &ENV);
    assert!(!run.ok && run.stderr.contains("plain-69.json") && run.stderr.contains("no known kind"), "{}", run.text());
    assert!(wt.is_dir(), "{}", run.text());
}

#[test]
fn a_malformed_run_file_is_reported_though_a_matching_one_exists() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w10", "70");
    runfile(&c, &["pr-up", "plain-70", "--clump", "70", "--pr", "7"]);
    // `plain-70.json` sorts before `zz.json`, so only a scan that goes on past
    // the match reports it.
    let bad = r#"{"run_id":"zz","clumps":[{"tickets":[1],"workspace":"/w/x","agent":"x","landed":false}]}"#;
    std::fs::write(c.home().join(".cache/spec-run/zz.json"), bad).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-70"], &ENV);
    assert!(!run.ok && run.stderr.contains("zz.json") && run.stderr.contains("neither a non-blank string nor null"), "{}", run.text());
    assert!(wt.is_dir(), "{}", run.text());
}

#[test]
fn an_unsettled_match_wins_over_a_settled_one_in_another_run_file() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w11", "71");
    let live: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(c.home().join(".cache/spec-run/plain-71.json")).unwrap()).unwrap();
    let mut old = live.clone();
    old["run_id"] = "aa-71".into();
    old["clumps"][0]["landed"] = "abc123".into();
    // `aa-71.json` sorts first, so a first-match read would see the settled one.
    std::fs::write(c.home().join(".cache/spec-run/aa-71.json"), old.to_string()).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-71"], &ENV);
    assert!(!run.ok && run.stderr.contains("a live session is in it: run plain-71 clump #71"), "{}", run.text());
    assert!(wt.is_dir(), "{}", run.text());
}

#[test]
fn a_settled_match_sorted_last_does_not_replace_the_unsettled_one() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w12", "72");
    let mut old: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(c.home().join(".cache/spec-run/plain-72.json")).unwrap()).unwrap();
    old["run_id"] = "zz-72".into();
    old["clumps"][0]["landed"] = "abc123".into();
    std::fs::write(c.home().join(".cache/spec-run/zz-72.json"), old.to_string()).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-72"], &ENV);
    assert!(!run.ok && run.stderr.contains("a live session is in it: run plain-72 clump #72"), "{}", run.text());
    assert!(wt.is_dir(), "{}", run.text());
}

#[test]
fn a_live_match_wins_over_an_unsettled_one_that_has_reported() {
    let c = Cleanup::new();
    let (r, wt) = plain_worker(&c, "w13", "73");
    let mut reported: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(c.home().join(".cache/spec-run/plain-73.json")).unwrap()).unwrap();
    reported["run_id"] = "aa-73".into();
    reported["clumps"][0]["pr_up"] = 7.into();
    std::fs::write(c.home().join(".cache/spec-run/aa-73.json"), reported.to_string()).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-73"], &ENV);
    assert!(!run.ok && run.stderr.contains("a live session is in it: run plain-73 clump #73"), "{}", run.text());
    assert!(wt.is_dir(), "{}", run.text());
}

#[test]
fn run_files_are_read_in_sorted_order_so_the_first_bad_one_is_named() {
    let c = Cleanup::new();
    let (r, _wt) = plain_worker(&c, "w14", "74");
    let bad = r#"{"run_id":"b","clumps":[{"tickets":[1],"workspace":"/w/x","agent":"x","landed":false}]}"#;
    for name in ["zz.json", "aa.json", "mm.json"] {
        std::fs::write(c.home().join(".cache/spec-run").join(name), bad).unwrap();
    }
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--unlock-agent", "a1b2", "implement-74"], &ENV);
    assert!(!run.ok && run.stderr.contains("aa.json") && !run.stderr.contains("mm.json"), "{}", run.text());
}
