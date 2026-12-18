//! Tests: `agy` `share` worktrees, run-file `subagent-*` branch cleanup,
//! and `--reap` / stale-report scope under `~/.gemini/antigravity-cli/worktrees/`.

use super::*;

const RUNFILE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../implement-spec/runfile.py");

fn agy_wt_dir(c: &Cleanup, conv: &str, name: &str) -> std::path::PathBuf {
    c.home().join(".gemini/antigravity-cli/worktrees").join(conv).join(name)
}

fn write_agy_run_file(
    c: &Cleanup,
    run_id: &str,
    repo: &std::path::Path,
    ticket: u32,
    wt: &std::path::Path,
    agent: &str,
    subagent_branch: &str,
    pr_up: Option<u32>,
) {
    let dir = c.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    let pr = pr_up.map_or_else(|| "null".to_string(), |p| p.to_string());
    let body = serde_json::json!({
        "run_id": run_id,
        "slots": 5,
        "controller": null,
        "repo": repo.display().to_string(),
        "clumps": [{
            "tickets": [ticket],
            "workspace": wt.display().to_string(),
            "agent": agent,
            "kind": "subagent",
            "backend": "agy",
            "subagent_branch": subagent_branch,
            "landed": null,
            "closed": null,
            "job": {"state": "none", "cores": 0},
            "pr_up": pr_up,
        }],
        "waivers": [],
        "holds": []
    });
    let _ = pr;
    std::fs::write(dir.join(format!("{run_id}.json")), body.to_string()).unwrap();
}

fn run_json(c: &Cleanup, run_id: &str) -> serde_json::Value {
    let t = std::fs::read_to_string(c.home().join(format!(".cache/spec-run/{run_id}.json"))).unwrap();
    serde_json::from_str(&t).unwrap()
}

fn agy_worker(
    c: &Cleanup,
    rel: &str,
    n: u32,
    conv: &str,
    subagent_branch: &str,
    pr_up: Option<u32>,
) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let (d, b) = (s(&r), format!("implement-{n}"));
    c.git_ok(&["-C", d, "branch", subagent_branch, "origin/main"]);
    c.git_ok(&["-C", d, "checkout", "-q", "-b", &b, "main"]);
    std::fs::write(r.join(format!("g{n}")), "work\n").unwrap();
    c.git_ok(&["-C", d, "add", "."]);
    c.git_ok(&["-C", d, "commit", "-qm", &b]);
    c.git_ok(&["-C", d, "push", "-q", "-u", "origin", &b]);
    c.git_ok(&["-C", d, "checkout", "-q", "main"]);
    let wt = agy_wt_dir(c, conv, subagent_branch);
    std::fs::create_dir_all(wt.parent().unwrap()).unwrap();
    c.worktree_add(&r, &[s(&wt), &b]);
    let run_id = format!("plain-{n}");
    write_agy_run_file(c, &run_id, &r, n, &wt, conv, subagent_branch, pr_up);
    c.squash_into(&r, &b, "main");
    (r, wt)
}

const ENV: [(&str, &str); 3] = [("MERGE_CLEANUP_RUNFILE", RUNFILE), ("GH_STATE", "CLOSED"), ("GH_LABELS", "")];

#[test]
fn unlocked_agy_share_worktree_is_removed_with_implement_and_run_file_subagent_branch() {
    let c = Cleanup::new();
    let sb = "subagent-Worker-71-self-abcd";
    let (r, wt) = agy_worker(&c, "agy1", 71, "conv-71", sb, Some(7));
    // An unrelated subagent-* branch must not be touched by pattern.
    c.git_ok(&["-C", s(&r), "branch", "subagent-other-keep", "origin/main"]);
    let sb_tip = c.rev(&r, sb);
    let sb_short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &sb_tip]);

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "implement-71"], &ENV);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists(), "worktree survived:\n{}", run.text());
    assert!(!c.has_branch(&r, "implement-71"), "{}", run.text());
    assert!(!c.has_branch(&r, sb), "subagent branch survived:\n{}", run.text());
    assert_eq!(c.rev(&r, &format!("refs/deleted/{sb}@{sb_short}")), sb_tip, "{}", run.text());
    assert!(c.has_branch(&r, "subagent-other-keep"), "unrelated subagent-* branch deleted");
    let squash = c.git_out(&["-C", s(&r), "log", "-1", "--format=%H", "--grep=(#7)", "origin/main"]);
    assert_eq!(run_json(&c, "plain-71")["clumps"][0]["landed"], squash, "{}", run.text());
}

#[test]
fn agy_subagent_branch_holding_unmerged_commits_is_refused_before_touching_anything() {
    let c = Cleanup::new();
    let sb = "subagent-Worker-72-self-abcd";
    let (r, wt) = agy_worker(&c, "agy2", 72, "conv-72", sb, Some(7));
    let other = r.join(".claude/worktrees/scratch");
    c.worktree_add(&r, &[s(&other), sb]);
    std::fs::write(other.join("extra"), "x\n").unwrap();
    c.git_ok(&["-C", s(&other), "add", "extra"]);
    c.git_ok(&["-C", s(&other), "commit", "-qm", "extra"]);
    c.git_ok(&["-C", s(&r), "worktree", "remove", "--force", s(&other)]);

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "implement-72"], &ENV);
    assert!(
        !run.ok && run.stderr.contains(&format!("refusing to delete {sb} — it holds 1 commit(s) not on origin/main")),
        "{}",
        run.text()
    );
    assert!(wt.is_dir() && c.has_branch(&r, "implement-72") && c.has_branch(&r, sb), "{}", run.text());
    assert!(run_json(&c, "plain-72")["clumps"][0]["landed"].is_null());
}

#[test]
fn agy_subagent_with_no_pr_up_in_run_file_is_refused_as_live() {
    let c = Cleanup::new();
    let sb = "subagent-Worker-73-self-abcd";
    let (r, wt) = agy_worker(&c, "agy3", 73, "conv-73", sb, None);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "implement-73"], &ENV);
    assert!(!run.ok && run.stderr.contains("a live session is in it: run plain-73 clump #73"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-73") && c.has_branch(&r, sb), "{}", run.text());
}

#[test]
fn reap_reaches_merged_agy_worktree_and_leaves_other_repos_agy_worktree_alone() {
    let c = Cleanup::new();
    let sb1 = "subagent-Worker-74-self-1111";
    let sb2 = "subagent-Worker-75-self-2222";
    let (r1, wt1) = agy_worker(&c, "agy4a", 74, "conv-74", sb1, Some(7));
    let (r2, wt2) = agy_worker(&c, "agy4b", 75, "conv-74", sb2, Some(7));

    // Dry run lists r1's agy worktree as would reap, never r2's.
    let dry = c.mc(Tools::Full, &["--reap", "--repo", s(&r1)], &ENV);
    assert!(dry.ok, "{}", dry.text());
    assert!(dry.has(&format!("  {}  would reap", wt1.display())), "{}", dry.text());
    assert!(!dry.has(&wt2.display().to_string()), "{}", dry.text());
    assert!(wt1.is_dir() && wt2.is_dir());

    // --yes removes r1's agy worktree + implement-74 + subagent-* branch and leaves r2 alone.
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r1), "--yes"], &ENV);
    assert!(run.ok, "{}", run.text());
    assert!(!wt1.exists() && !c.has_branch(&r1, "implement-74") && !c.has_branch(&r1, sb1), "{}", run.text());
    assert!(run.has(&format!("  {}  reaped", wt1.display())), "{}", run.text());
    assert!(wt2.is_dir() && c.has_branch(&r2, "implement-75") && c.has_branch(&r2, sb2), "{}", run.text());
    assert!(!run.has(&wt2.display().to_string()), "{}", run.text());
}

#[test]
fn stale_report_includes_this_repos_idle_clean_agy_worktree_and_excludes_other_repos() {
    let c = Cleanup::new();
    let r1 = c.mkfixture("agy5a");
    let r2 = c.mkfixture("agy5b");
    let wt_target = r1.join(".claude/worktrees/implement-76");
    c.worktree_add(&r1, &[s(&wt_target), "caneff/ff-merged"]);

    let agy_r1 = agy_wt_dir(&c, "conv-5", "subagent-stale-self-3333");
    let agy_r2 = agy_wt_dir(&c, "conv-5", "subagent-other-self-4444");
    std::fs::create_dir_all(agy_r1.parent().unwrap()).unwrap();
    c.worktree_add(&r1, &["--detach", s(&agy_r1), "origin/main"]);
    c.worktree_add(&r2, &["--detach", s(&agy_r2), "origin/main"]);

    let run = c.mc(Tools::Full, &["--repo", s(&r1), "caneff/ff-merged", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    let stale = run.stale();
    assert!(stale.contains(&agy_r1.display().to_string()), "stale: {stale:?}\n{}", run.text());
    assert!(!stale.contains(&agy_r2.display().to_string()), "stale: {stale:?}\n{}", run.text());
}
