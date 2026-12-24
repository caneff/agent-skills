
use super::*;

#[test]
fn reap_run_from_inside_a_workspace_never_deletes_the_ground_it_stands_on() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r39", &["112", "113"]);
    let (here, next) = (r.join(".claude/worktrees/implement-112"), r.join(".claude/worktrees/implement-113"));
    let tip = c.rev(&r, "implement-113");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);

    let run = c.mc_in(Tools::Full, &here, &["--reap", "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(here.is_dir() && c.has_branch(&r, "implement-112"), "{}", run.text());
    assert!(run.has(&format!("  {}  this run's own directory, not removed", here.display())), "{}", run.text());
    assert!(!next.exists() && !c.has_branch(&r, "implement-113"), "{}", run.text());
    assert_eq!(c.git_out(&["-C", s(&r), "ls-remote", "--heads", "origin", "refs/heads/implement-113"]), "", "{}", run.text());
    assert_eq!(c.rev(&r, &format!("refs/deleted/implement-113@{short}")), tip, "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_workspace_that_goes_dirty_between_the_plan_and_the_removal_is_refused_not_failed() {
    // A guard that refuses in pass 2 is an answer (skipped and named, exit 0),
    // not a failed run. The race in the small: a pre-push hook fired by the
    // first workspace's cleanup drops a file in the second.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r40", &["114", "115"]);
    let (first, second) = (r.join(".claude/worktrees/implement-114"), r.join(".claude/worktrees/implement-115"));
    let hook = r.join(".git/hooks/pre-push");
    write_executable(&hook, &format!("#!/bin/sh\necho unsaved > {}/notes\n", second.display()));

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!first.exists() && !c.has_branch(&r, "implement-114"), "{}", run.text());
    let want = format!("  {}  dirty, not removed: 1 untracked file(s) would be lost: notes (refused at removal)", second.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(second.is_dir() && c.has_branch(&r, "implement-115"), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn reap_pointed_at_a_workspace_still_cleans_up_every_workspace() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r41", &["116", "117"]);
    let wts = r.join(".claude/worktrees");
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&wts.join("implement-116")), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    for n in ["116", "117"] {
        assert!(!wts.join(format!("implement-{n}")).exists(), "implement-{n}: {}", run.text());
        assert!(!c.has_branch(&r, &format!("implement-{n}")), "implement-{n}: {}", run.text());
        assert_eq!(c.git_out(&["-C", s(&r), "ls-remote", "--heads", "origin", &format!("refs/heads/implement-{n}")]), "", "{}", run.text());
    }
    assert_eq!(deleted_records(&c, &r).len(), 2, "{:?}", deleted_records(&c, &r));
    assert!(run.has("reap summary: 2 reaped, 0 skipped"), "{}", run.text());
}

#[test]
fn a_branch_that_moved_to_another_worktree_since_the_plan_is_refused() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r42", &["118", "119"]);
    let (first, planned) = (r.join(".claude/worktrees/implement-118"), r.join(".claude/worktrees/implement-119"));
    let moved_to = c.root().join("r42-elsewhere");
    let hook = r.join(".git/hooks/pre-push");
    write_executable(
        &hook,
        &format!(
            "#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n\
             git -C {repo} worktree remove --force {planned}\n\
             git -C {repo} worktree add -q {moved} implement-119\n",
            repo = r.display(),
            planned = planned.display(),
            moved = moved_to.display()
        ),
    );

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!first.exists() && !c.has_branch(&r, "implement-118"), "{}", run.text());
    assert!(moved_to.is_dir() && c.has_branch(&r, "implement-119"), "the moved worktree was touched:\n{}", run.text());
    let want = format!("  {}  moved since the plan, not removed: {} now holds implement-119", planned.display(), moved_to.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_branch_that_moved_into_the_primary_checkout_since_the_plan_is_refused() {
    // The re-check must not use the linked-only lookup: a primary checkout
    // holding the branch would read as no holder, and the cleanup would
    // switch it off the branch and delete the branch.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r43", &["118", "119"]);
    let (first, planned) = (r.join(".claude/worktrees/implement-118"), r.join(".claude/worktrees/implement-119"));
    let hook = r.join(".git/hooks/pre-push");
    write_executable(
        &hook,
        &format!(
            "#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n\
             git -C {repo} worktree remove --force {planned}\n\
             git -C {repo} checkout -q implement-119\n",
            repo = r.display(),
            planned = planned.display(),
        ),
    );

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!first.exists() && !c.has_branch(&r, "implement-118"), "{}", run.text());
    assert!(c.has_branch(&r, "implement-119"), "the branch the primary checkout holds was deleted:\n{}", run.text());
    let head = c.git_out(&["-C", s(&r), "branch", "--show-current"]);
    assert_eq!(head.trim(), "implement-119", "the primary checkout was moved off it:\n{}", run.text());
    let want = format!("  {}  moved since the plan, not removed: {} now holds implement-119", planned.display(), r.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_branch_with_no_holder_at_all_since_the_plan_still_reaps() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r44", &["118", "119"]);
    let planned = r.join(".claude/worktrees/implement-119");
    let hook = r.join(".git/hooks/pre-push");
    write_executable(
        &hook,
        &format!("#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\ngit -C {} worktree remove --force {} || true\n", r.display(), planned.display()),
    );

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-119"), "{}", run.text());
    assert!(run.has("reap summary: 2 reaped, 0 skipped"), "{}", run.text());
}

#[test]
fn a_worktree_listing_that_git_cannot_read_refuses_the_recheck_rather_than_reaping() {
    // Only `worktree list` may fail, and only after the plan: a repo broken
    // wholesale fails `is_merged` too, and the run would refuse as "not
    // merged", passing on unpatched code for the wrong reason. So the
    // fixture's `git` stub is wrapped to fail that one subcommand once a
    // pre-push hook's marker exists.
    let c = Cleanup::new();
    let real_git = support::cleanup::which("git");
    let marker = c.root().join("worktree-list-broken");
    replace_git_with(
        &c,
        "full",
        format!(
            "#!/bin/sh\ncase \" $* \" in\n  *' worktree list --porcelain '*)\n    [ -e \"{marker}\" ] && {{ echo 'fatal: listing refused' >&2; exit 1; }}\n    ;;\nesac\nexec \"{real_git}\" \"$@\"\n",
            marker = marker.display(),
            real_git = real_git.display()
        ),
    );

    let r = reap_repo(&c, "r45", &["118", "119"]);
    let planned = r.join(".claude/worktrees/implement-119");
    let hook = r.join(".git/hooks/pre-push");
    write_executable(&hook, &format!("#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n: > \"{}\"\n", marker.display()));

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(c.has_branch(&r, "implement-119"), "the branch was deleted despite a listing git could not read:\n{}", run.text());
    assert!(planned.is_dir(), "the worktree was removed despite a listing git could not read:\n{}", run.text());
    let want = format!(
        "  {}  could not list worktrees, not removed: git worktree list failed in {}: fatal: listing refused (refused at removal)",
        planned.display(),
        r.display()
    );
    assert!(run.has(&want), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_workspace_whose_path_resolves_outside_the_repo_is_not_a_candidate() {
    // git resolves a worktree's path when it registers it, so `git worktree
    // add` through a symlink under .claude/worktrees/ records the outside
    // path; this test states the boundary, and the containment check
    // resolving both sides keeps it true if git's own spelling ever changes.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r43", &["120"]);
    let outside = c.root().join("r43-outside");
    std::fs::create_dir_all(&outside).unwrap();
    c.mk_implement_branch(&r, "121");
    std::os::unix::fs::symlink(&outside, r.join(".claude/worktrees/link")).unwrap();
    c.worktree_add(&r, &[s(&r.join(".claude/worktrees/link/implement-121")), "implement-121"]);

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok && run.has("reap plan: 1 implement-* workspace(s) under"), "{}", run.text());
    assert!(outside.join("implement-121").is_dir() && c.has_branch(&r, "implement-121"), "{}", run.text());
    assert!(!run.has("implement-121"), "{}", run.text());
    assert!(!r.join(".claude/worktrees/implement-120").exists(), "{}", run.text());
}

#[test]
fn a_workspace_whose_directory_is_already_gone_still_has_its_branch_cleaned_up() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r44", &["122"]);
    let wt = r.join(".claude/worktrees/implement-122");
    std::fs::remove_dir_all(&wt).unwrap();
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-122"), "{}", run.text());
    assert!(run.has(&format!("  {}  reaped", wt.display())), "{}", run.text());
}

#[test]
fn a_script_written_while_sibling_threads_spawn_still_executes() {
    // Without the fork lock the script is "text file busy" to whoever execs
    // it, and merge-cleanup reads its fake `git` as failed.
    let c = Cleanup::new();
    let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let spawners: Vec<_> = (0..4)
        .map(|_| {
            let stop = stop.clone();
            std::thread::spawn(move || {
                while !stop.load(std::sync::atomic::Ordering::Relaxed) {
                    spawn(std::process::Command::new("true").stdin(std::process::Stdio::null())).unwrap().wait().unwrap();
                }
            })
        })
        .collect();
    let mut failures = Vec::new();
    for i in 0..400 {
        let script = c.root().join(format!("fake-{i}"));
        // Padded so the file stays open for writing long enough for a fork on
        // another thread to land inside the write.
        write_executable(&script, &format!("#!/bin/sh\n# {}\nexit 0\n", "x".repeat(2 << 20)));
        match spawn(&mut std::process::Command::new(&script)) {
            Ok(mut child) => {
                child.wait().unwrap();
            }
            Err(e) => failures.push(format!("{i}: {e}")),
        }
    }
    stop.store(true, std::sync::atomic::Ordering::Relaxed);
    for t in spawners {
        t.join().unwrap();
    }
    assert!(failures.is_empty(), "{failures:?}");
}
