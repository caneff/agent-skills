//! Tier from the ticket body, and `--run`.

use super::*;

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
