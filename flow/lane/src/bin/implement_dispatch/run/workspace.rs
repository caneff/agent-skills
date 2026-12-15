//! The workspace, its git setup, and the herdr pane with the agent in it.

use super::*;

/// `git worktree add` off the base, its Node dependencies, and the branch's
/// recorded fork point and base.
pub(super) fn create(site: &Site, default: &str, base: &Base, home: &str, claim: &Claim) -> Result<(), ExitCode> {
    let Site { primary, branch, wt, .. } = site;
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
    // A relative `core.hooksPath` (husky's `.husky/_`) names a different dir in
    // every worktree, none of them guarded (#2499): point this worktree at the
    // primary's, where the guard is installed. Scoped to the worktree, so the
    // primary and every other worktree keep resolving as they did.
    if relative_hooks_path(&primary).is_some() {
        if let Err(why) = share_hooks_dir(&primary, &wt.to_string_lossy()) {
            return Err(claim.fail("pointing the workspace at the guarded hooks dir", &why));
        }
    }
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
    Ok(())
}

/// The workspace's hooks are the guard's, and claude trusts its path.
pub(super) fn prepare(site: &Site, controller: &Controller, claim: &Claim) -> Result<(), ExitCode> {
    let wt = &site.wt;
    let Controller { home, claude_json_path, .. } = controller;
    if let Err(why) = check_worktree_hooks(&wt.to_string_lossy()) {
        return Err(claim.fail("checking the workspace's git hooks", &why));
    }

    let lock = format!("{home}/.claude.json.implement-dispatch.lock");
    let self_exe = env::current_exe().map(|p| p.display().to_string()).unwrap_or_else(|_| "implement-dispatch".to_string());
    let seed = runner::run("flock", &["-w", "30", &lock, &self_exe, "--seed-trust", &claude_json_path, wt.to_str().unwrap_or("")]);
    claim.step("trust pre-seed", seed, Some(&format!("timed out waiting for {lock}")))?;
    Ok(())
}

/// Opens the workspace in herdr and starts claude in its pane, which it returns.
pub(super) fn start_agent(model: &str, site: &Site, home: &str, claim: &Claim) -> Result<String, ExitCode> {
    let Site { primary, branch, wt, agent, .. } = site;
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
    Ok(pane)
}
