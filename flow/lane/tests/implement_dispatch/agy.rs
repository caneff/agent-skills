//! `--backend agy` (subagent-only, model tiers, Gemini quota gate, and shared caps).

use super::*;

#[test]
fn agy_backend_without_subagent_is_refused_and_claims_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let out = std::process::Command::new(support::bin_path())
        .args(["--repo", repo.to_str().unwrap(), "--backend", "agy", "--run", "run-1", "395"])
        .env("HOME", f.home())
        .env("PATH", f.path_env())
        .env("CALL_LOG", f.call_log())
        .output()
        .unwrap();
    assert!(refused(&out, &f.calls(), &repo, "395", "pass --subagent"), "{}", out_text(&out));
}

#[test]
fn agy_backend_refuses_spec_mode_with_or_without_subagent_and_claims_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    for args in [
        vec!["--repo", repo.to_str().unwrap(), "--backend", "agy", "--spec", "395"],
        vec!["--repo", repo.to_str().unwrap(), "--backend", "agy", "--spec", "395", "--subagent", "--run", "run-1"],
    ] {
        let out = f.dispatch(&args, &spec_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "--spec"), "{args:?}: {}", out_text(&out));
    }
}

#[test]
fn agy_backend_is_refused_with_branch_only_and_await_slot() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let r = repo.to_str().unwrap();
    for (args, want) in [
        (vec!["--repo", r, "--spec", "395", "--branch-only", "--backend", "agy"], "--branch-only takes only"),
        (vec!["--repo", r, "--await-slot", "--backend", "agy"], "--await-slot takes only"),
    ] {
        let out = f.dispatch(&args, &default_scenario());
        assert!(!out.status.success(), "{args:?}: {}", out_text(&out));
        assert!(out_text(&out).contains(want), "{args:?}: {}", out_text(&out));
    }
}

#[test]
fn unknown_backend_is_refused_claiming_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--backend", "bogus", "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "claude or agy"), "{}", out_text(&out));
}

#[test]
fn omitting_backend_picks_agy_when_antigravity_agent_is_non_empty_even_with_claudecode() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("ANTIGRAVITY_AGENT", "1"), ("CLAUDECODE", "1")]);
    // The backend is agy, so the claude-only model default is refused; the
    // dispatch otherwise goes through as a subagent prep.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--model", "sonnet", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "--model for --backend agy must be flash|pro|inherit"), "{}", out_text(&out));
}

#[test]
fn omitting_backend_defaults_to_claude_when_antigravity_agent_is_unset_or_empty() {
    for env_val in [None, Some("")] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = match env_val {
            Some(v) => with(&default_scenario(), &[("ANTIGRAVITY_AGENT", v), ("CLAUDECODE", "1")]),
            None => with(&default_scenario(), &[("CLAUDECODE", "1")]),
        };
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(out.status.success(), "{env_val:?}: {}", out_text(&out));
    }
}

fn setup_gemini_gates(f: &Fixture, exit_code: i32, stdout: &str, stderr: &str) {
    let skills = f.home().join(".agents/skills");
    let impl_dir = skills.join("implement");
    std::fs::create_dir_all(&impl_dir).unwrap();
    let gate = impl_dir.join("gemini-usage-gate.py");
    std::fs::write(
        &gate,
        format!(
            "#!/usr/bin/env python3\nimport os, sys\nlog = os.environ.get('CALL_LOG')\nif log:\n    with open(log, 'a') as fh:\n        fh.write('gemini-usage-gate.py ' + ' '.join(sys.argv[1:]) + '\\n')\nsys.stdout.write({stdout:?})\nsys.stderr.write({stderr:?})\nsys.exit({exit_code})\n"
        ),
    )
    .unwrap();
    let macr = skills.join("multi-axis-code-review");
    if !macr.exists() {
        std::os::unix::fs::symlink(concat!(env!("CARGO_MANIFEST_DIR"), "/../../multi-axis-code-review"), &macr).unwrap();
    }
}

fn agy_subagent(args: &[&str], extra: &[(&'static str, &'static str)]) -> (Fixture, std::path::PathBuf, std::process::Output) {
    let f = Fixture::new();
    f.reset_home(true);
    setup_gemini_gates(&f, 0, "12.5 1790000000\n", "");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let mut argv = vec!["--repo", repo.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1"];
    argv.extend(args);
    let out = f.dispatch(&argv, &with(&default_scenario(), extra));
    (f, repo, out)
}

#[test]
fn agy_subagent_defaults_to_flash_claims_ticket_creates_nothing_and_sets_review_model_pro() {
    let (f, repo, out) = agy_subagent(&["395"], &[]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().contains("issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress"),
        "not claimed: {}",
        f.calls()
    );
    let out_s = support::stdout(&out);
    let prepared = out_s.lines().find(|l| l.starts_with("prepared ")).unwrap_or("");
    assert!(prepared.contains("prepared #395 (flash, heavy tier"), "{prepared}");
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 --tier heavy --controller subagent --run run-1"), "{prompt}");
    assert!(prompt.contains("review_launch.py --review-model pro"), "{prompt}");
    assert!(prompt.contains("git switch -c implement-395 origin/main"), "{prompt}");
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
    assert!(
        !std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap_or_default().contains(".claude/worktrees"),
        "agy touched .git/info/exclude"
    );
    assert_eq!(git_out(&repo, &["rev-parse", "--verify", "-q", "refs/heads/implement-395"]), "");
    for banned in ["herdr worktree", "herdr pane", "herdr agent start", "herdr agent prompt"] {
        assert!(!f.calls().contains(banned), "{banned}: {}", f.calls());
    }
}

#[test]
fn agy_subagent_skips_claude_worktree_exclude_even_with_gitignore_negation() {
    let f = Fixture::new();
    f.reset_home(true);
    setup_gemini_gates(&f, 0, "12.5 1790000000\n", "");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::write(repo.join(".gitignore"), "!.claude/worktrees/\n").unwrap();
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(
        &["--repo", repo.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1", "395"],
        &default_scenario(),
    );
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap_or_default().contains(".claude/worktrees"));
}

#[test]
fn agy_subagent_slice_omits_review_model_note() {
    let f = Fixture::new();
    f.reset_home(true);
    setup_gemini_gates(&f, 0, "12.5 1790000000\n", "");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(
        &["--repo", repo.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1", "395"],
        &scenario,
    );
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.contains("Slice of spec #500"), "{prompt}");
    assert!(!prompt.contains("--review-model"), "{prompt}");
}

#[test]
fn agy_subagent_model_tiers_map_review_model_and_accept_clump() {
    let (_f, _repo, pro_out) = agy_subagent(&["--model", "pro", "--clump", "396", "395"], &[]);
    assert!(pro_out.status.success(), "{}", out_text(&pro_out));
    let pro_s = support::stdout(&pro_out);
    let pro_prepared = pro_s.lines().find(|l| l.starts_with("prepared ")).unwrap_or("");
    assert!(pro_prepared.contains("prepared #395 #396 (pro, heavy tier"), "{pro_prepared}");
    let pro_prompt = printed_prompt(&pro_out);
    assert!(pro_prompt.contains("-- Clump: "), "{pro_prompt}");
    assert!(pro_prompt.contains("review_launch.py --review-model pro"), "{pro_prompt}");

    let (_f2, _repo2, inh_out) = agy_subagent(&["--model", "inherit", "395"], &[]);
    assert!(inh_out.status.success(), "{}", out_text(&inh_out));
    let inh_s = support::stdout(&inh_out);
    let inh_prepared = inh_s.lines().find(|l| l.starts_with("prepared ")).unwrap_or("");
    assert!(inh_prepared.contains("prepared #395 (inherit, heavy tier"), "{inh_prepared}");
    let inh_prompt = printed_prompt(&inh_out);
    assert!(inh_prompt.contains("review_launch.py --review-model inherit"), "{inh_prompt}");
}

#[test]
fn agy_backend_refuses_claude_models_and_unknown_models_naming_valid_tiers() {
    for bad in ["sonnet", "opus", "flash_lite", "bogus"] {
        let (f, repo, out) = agy_subagent(&["--model", bad, "395"], &[]);
        assert!(refused(&out, &f.calls(), &repo, "395", "flash|pro|inherit"), "{bad}: {}", out_text(&out));
    }
}

#[test]
fn explicit_backend_claude_overrides_antigravity_agent_env() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&default_scenario(), &[("ANTIGRAVITY_AGENT", "1")]);
    let out = f.dispatch(
        &["--repo", repo.to_str().unwrap(), "--backend", "claude", "--subagent", "--run", "run-1", "395"],
        &scenario,
    );
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(support::stdout(&out).contains("prepared #395 (sonnet,"), "{}", out_text(&out));
    assert!(!printed_prompt(&out).contains("--review-model"), "{}", out_text(&out));
}

fn dispatch_with_quota(
    exit_code: i32,
    stdout: &str,
    stderr: &str,
    lift_offset_secs: Option<i64>,
) -> (Fixture, std::path::PathBuf, std::process::Output) {
    let f = Fixture::new();
    f.reset_home(true);
    setup_gemini_gates(&f, exit_code, stdout, stderr);
    if let Some(offset) = lift_offset_secs {
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs() as i64;
        let dir = f.home().join(".cache/agent-skills");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("claude-usage-gate-lift"), format!("{}\n", now + offset)).unwrap();
    }
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(
        &["--repo", repo.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1", "395"],
        &default_scenario(),
    );
    (f, repo, out)
}

#[test]
fn agy_quota_gate_refuses_at_or_above_block_percent_and_on_unknown_claiming_nothing() {
    for (exit_code, stdout, stderr, want) in [
        (0, "95 1790000000\n", "", "95%"),
        (0, "99.5 1790000000\n", "", "99.5%"),
        (30, "unknown\n", "gemini usage unknown: no token\n", "unknown"),
    ] {
        let (f, repo, out) = dispatch_with_quota(exit_code, stdout, stderr, None);
        assert!(refused(&out, &f.calls(), &repo, "395", want), "{stdout:?}: {}", out_text(&out));
        assert!(f.calls().contains("gemini-usage-gate.py --percent"), "gate not invoked: {}", f.calls());
    }

    let (_f, _repo, ok_out) = dispatch_with_quota(0, "94.9 1790000000\n", "", None);
    assert!(ok_out.status.success(), "{}", out_text(&ok_out));
}

#[test]
fn agy_quota_gate_honours_unexpired_lift_for_capped_but_never_for_unknown() {
    let (_f, _repo, ok_lift) = dispatch_with_quota(0, "98 1790000000\n", "", Some(3600));
    assert!(ok_lift.status.success(), "{}", out_text(&ok_lift));

    let (f_unk, repo_unk, out_unk) = dispatch_with_quota(30, "unknown\n", "gemini usage unknown: no reading\n", Some(3600));
    assert!(refused(&out_unk, &f_unk.calls(), &repo_unk, "395", "unknown"), "{}", out_text(&out_unk));

    let (f_exp, repo_exp, out_exp) = dispatch_with_quota(0, "95 1790000000\n", "", Some(-60));
    assert!(refused(&out_exp, &f_exp.calls(), &repo_exp, "395", "95%"), "{}", out_text(&out_exp));
}

#[test]
fn claude_backend_does_not_run_gemini_usage_gate() {
    let f = Fixture::new();
    f.reset_home(true);
    setup_gemini_gates(&f, 30, "unknown\n", "");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(
        &["--repo", repo.to_str().unwrap(), "--backend", "claude", "--subagent", "--run", "run-1", "395"],
        &default_scenario(),
    );
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!f.calls().contains("gemini-usage-gate.py"), "{}", f.calls());
}

fn write_agy_run_file(f: &Fixture, id: &str, repo: &std::path::Path, clumps: &[(&[u32], bool)]) {
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    let rows: Vec<String> = clumps
        .iter()
        .map(|(ts, settled)| {
            let lowest = *ts.iter().min().unwrap();
            let ws = f.home().join(format!(".gemini/antigravity-cli/worktrees/conv-1/subagent-Worker-{lowest}-self-abcd"));
            serde_json::json!({
                "tickets": ts,
                "workspace": ws.display().to_string(),
                "agent": format!("conv-{lowest}"),
                "kind": "subagent",
                "backend": "agy",
                "subagent_branch": format!("subagent-Worker-{lowest}-self-abcd"),
                "landed": if *settled { serde_json::json!("abc123") } else { serde_json::Value::Null },
                "closed": serde_json::Value::Null,
            })
            .to_string()
        })
        .collect();
    let body = format!(r#"{{"run_id":"{id}","repo":"{}","clumps":[{}]}}"#, repo.display(), rows.join(","));
    std::fs::write(dir.join(format!("{id}.json")), body).unwrap();
}

#[test]
fn unsettled_agy_subagent_clumps_count_toward_shared_box_cap_and_repo_worker_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    setup_gemini_gates(&f, 0, "10 1790000000\n", "");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let others: Vec<(u32, bool)> = (0..25).map(|i| (700 + i, false)).collect();
    caps::write_run_file(&f, "run-other", std::path::Path::new("/r/other"), &others);
    write_agy_run_file(&f, "run-agy", &repo, &[(&[801], false), (&[802], false), (&[805, 803], false)]);
    seed_run_file(&f, None, "run-1");

    let out_agy = f.dispatch(
        &["--repo", repo.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1", "395"],
        &default_scenario(),
    );
    assert!(refused(&out_agy, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28"), "{}", out_text(&out_agy));
    assert_eq!(out_agy.status.code(), Some(69));

    let out_claude = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out_claude, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28"), "{}", out_text(&out_claude));
    assert_eq!(out_claude.status.code(), Some(69));

    let f2 = Fixture::new();
    f2.reset_home(true);
    setup_gemini_gates(&f2, 0, "10 1790000000\n", "");
    let repo2 = f2.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo2, "- **Dispatch cap**: at most 2 workers.\n");
    // Unsorted multi-ticket clump [805, 801] must count under lowest (801).
    write_agy_run_file(&f2, "run-agy", &repo2, &[(&[805, 801], false), (&[802], false), (&[803], true)]);
    seed_run_file(&f2, None, "run-1");

    let out2 = f2.dispatch(
        &["--repo", repo2.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1", "395"],
        &default_scenario(),
    );
    assert!(
        refused(&out2, &f2.calls(), &repo2, "395", "2 sudokupad-scripts workers are live, at the cap of 2"),
        "{}",
        out_text(&out2)
    );
    assert_eq!(out2.status.code(), Some(69));

    // Non-integer ticket entry in a clump fails closed rather than filtering out.
    let bad = r#"{"run_id":"run-bad-t","repo":"repo","clumps":[{"tickets":[801,"bad"],"workspace":"/w","agent":"a","kind":"subagent","landed":null,"closed":null}]}"#;
    std::fs::write(f2.home().join(".cache/spec-run/run-bad-t.json"), bad).unwrap();
    let out_bad = f2.dispatch(
        &["--repo", repo2.to_str().unwrap(), "--backend", "agy", "--subagent", "--run", "run-1", "395"],
        &default_scenario(),
    );
    assert!(refused(&out_bad, &f2.calls(), &repo2, "395", "not a clump"), "{}", out_text(&out_bad));
}
