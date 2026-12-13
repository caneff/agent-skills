//! Open blockers, and the run file that can waive one.

use super::*;

/// `implement-spec/runfile.py`'s run-id grammar, `[A-Za-z0-9][A-Za-z0-9._-]*`
/// with no `..`: the id names the run file, and it rides in a one-line brief
/// where a space or quote would split it.
pub(crate) fn valid_run_id(s: &str) -> bool {
    let mut chars = s.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphanumeric())
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
        && !s.contains("..")
}

/// Where `implement-spec/runfile.py` keeps run `id`: `$SPEC_RUN_CACHE_DIR` when
/// set and non-empty, with a leading `~` expanded, else `~/.cache/spec-run`.
pub(crate) fn run_file_path(id: &str) -> PathBuf {
    let home = env::var("HOME").unwrap_or_default();
    let dir = match env::var("SPEC_RUN_CACHE_DIR") {
        Ok(d) if d == "~" => home,
        Ok(d) if d.starts_with("~/") => format!("{home}{}", &d[1..]),
        Ok(d) if !d.is_empty() => d,
        _ => format!("{home}/.cache/spec-run"),
    };
    Path::new(&dir).join(format!("{id}.json"))
}

/// The reason of the run file's `open-blocker` waiver for ticket `n`, if it
/// records one (`implement-spec/runfile.py waive`). A file with no `waivers`
/// key has none. A list that cannot be read is an `Err`, never "no waiver".
pub(crate) fn open_blocker_waiver(run_id: &str, n: &str) -> Result<Option<String>, String> {
    let file = run_file_path(run_id);
    let bad = |why: String| format!("could not read the waivers in {}: {why}", file.display());
    let text = std::fs::read_to_string(&file).map_err(|e| bad(e.to_string()))?;
    let run: Value = serde_json::from_str(&text).map_err(|e| bad(e.to_string()))?;
    let Some(waivers) = run.get("waivers") else { return Ok(None) };
    let waivers = waivers.as_array().ok_or_else(|| bad("`waivers` is not a list".to_string()))?;
    for w in waivers {
        let (Some(ticket), Some(hold), Some(reason)) = (w["ticket"].as_u64(), w["hold"].as_str(), w["reason"].as_str()) else {
            return Err(bad(format!("not a waiver: {w}")));
        };
        // The reason rides in the one-line brief.
        if reason.contains(['\n', '\r']) {
            return Err(bad(format!("not a one-line reason: {w}")));
        }
        if hold == "open-blocker" && ticket.to_string() == n {
            return Ok(Some(reason.to_string()));
        }
    }
    Ok(None)
}

/// The ticket numbers whose PR merged into `spec-<p>`: each merged PR's bare
/// `Closes #<n>` body lines, as `frontier_fetch.py`'s `fetch_landed`
/// reads them (GitHub's closing references stay empty for a PR into a
/// non-default branch). A slice merged there stays open until the
/// integration PR closes it, so open alone would stall every dependent slice
/// of the run.
pub(crate) fn landed_on(slug: &str, spec: &str) -> Result<Vec<String>, String> {
    let bodies = quiet_stdout_bounded(
        "gh",
        &["pr", "list", "--repo", slug, "--base", &format!("spec-{spec}"), "--state", "merged", "--limit", "500", "--json", "body", "--jq", ".[].body"],
        gh_query_timeout(),
    )?
    .ok_or_else(|| format!("could not read the PRs merged into spec-{spec}, so landed blockers cannot be told from open ones"))?;
    let mut landed: Vec<String> = Vec::new();
    for line in bodies.lines() {
        let l = line.trim();
        if let Some(n) = l.get(..7).filter(|h| h.eq_ignore_ascii_case("closes ")).and_then(|_| l[7..].trim().strip_prefix('#')) {
            if !n.is_empty() && n.chars().all(|c| c.is_ascii_digit()) {
                landed.push(n.to_string());
            }
        }
    }
    Ok(landed)
}

/// The open issues that block `n`: GitHub's own dependency edges (open
/// blockers only, every page), and each `#<m>` its declared `Blocked by`
/// names that is open now. A blocker that is another ticket of this clump, or
/// that landed on the slice's integration branch, is met. Any read that fails
/// is an `Err`, and so is a declaration that cannot be told apart from
/// another: a blocker nobody could read is not "none". A blocker in another
/// repo is returned as `owner/name#<n>`, never matched against a bare number.
pub(crate) fn open_blockers(slug: &str, n: &str, body: Option<&str>, clump: &[String], landed: &[String]) -> Result<Vec<String>, Refusal> {
    let jq = format!(
        ".[] | select(.state == \"open\") | if (.repository_url | endswith(\"/repos/{slug}\")) then (.number | tostring) else ((.repository_url | sub(\".*/repos/\"; \"\")) + \"#\" + (.number | tostring)) end"
    );
    let native = quiet_stdout_bounded(
        "gh",
        &["api", "--paginate", &format!("repos/{slug}/issues/{n}/dependencies/blocked_by"), "--jq", &jq],
        gh_query_timeout(),
    )
    .map_err(Refusal::read)?
    .ok_or_else(|| Refusal::read(format!("could not read #{n}'s blockers from GitHub")))?;
    let mut open: Vec<String> = native.split_whitespace().map(str::to_string).collect();
    let refs = match body.map(declared_blockers) {
        Some(Declared::Text(t)) => bare_refs(&t),
        Some(Declared::Ambiguous) => return Err(Refusal::answer(format!("#{n} declares its blockers more than once, so which is its own cannot be told; leave one `Blocked by`"))),
        Some(Declared::Silent) | None => Vec::new(),
    };
    for r in refs {
        if open.contains(&r) || landed.contains(&r) {
            continue;
        }
        match lane::issue_state::read_timeout(slug, &r, gh_query_timeout()).map_err(Refusal::read)? {
            Some(i) if i.state == "OPEN" => open.push(r),
            Some(_) => {}
            None => return Err(Refusal::read(format!("#{n} names blocker #{r}, which could not be read"))),
        }
    }
    open.retain(|b| b != n && !clump.contains(b) && !landed.contains(b));
    Ok(open)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// `valid_run_id` copies `implement-spec/runfile.py`'s grammar, and an id one
    /// accepts and the other refuses is a brief naming a run file the run
    /// cannot open, or a run id dispatch will not carry. Ask runfile.py.
    #[test]
    fn run_id_grammar_matches_runfile_py() {
        let ids = [
            "run-2026-09-27", "a", "1", "A.b_c-9", "run.x", "a.", "-a", ".a", "_a", "a..b", "..", "a/b", "a b", "a\"b", "a\n", "",
            "\u{e9}t\u{e9}", "a\u{e9}",
        ];
        let script = r#"
import json, sys
sys.path.insert(0, sys.argv[1])
import runfile
out = []
for i in json.load(sys.stdin):
    try:
        runfile.checked_run_id(i); out.append(True)
    except runfile.RunFileError:
        out.append(False)
print(json.dumps(out))
"#;
        let runfile_dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../../implement-spec");
        let mut child = std::process::Command::new("python3")
            .args(["-c", script, runfile_dir])
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::piped())
            .spawn()
            .expect("python3 runs");
        std::io::Write::write_all(child.stdin.as_mut().unwrap(), serde_json::to_string(&ids).unwrap().as_bytes()).unwrap();
        drop(child.stdin.take());
        let out = child.wait_with_output().unwrap();
        assert!(out.status.success(), "runfile.py check failed: {}", String::from_utf8_lossy(&out.stderr));
        let theirs: Vec<bool> = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(theirs.len(), ids.len());
        for (id, py) in ids.iter().zip(theirs) {
            assert_eq!(valid_run_id(id), py, "{id:?}: implement-dispatch says {}, runfile.py says {py}", valid_run_id(id));
        }
    }
}
