//! Open blockers, and the run file that can waive one.

use super::*;
use lane::ticket_body::{section_blockers, SectionBlockers};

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

/// `s` past the blanks it must open with, or `None` when it opens with none.
fn after_blanks(s: &str) -> Option<&str> {
    s.starts_with([' ', '\t']).then(|| s.trim_start_matches([' ', '\t']))
}

/// `s` past a leading `word`, in any case, and the blanks that must follow it.
fn after_word<'a>(s: &'a str, word: &str) -> Option<&'a str> {
    let rest = s.get(word.len()..).filter(|_| s[..word.len()].eq_ignore_ascii_case(word))?;
    after_blanks(rest)
}

/// `s` past one of GitHub's closing keywords, its optional colon and blanks.
fn after_keyword(s: &str) -> Option<&str> {
    let end = s.find(|c: char| !c.is_ascii_alphabetic()).unwrap_or(s.len());
    let word = s[..end].to_ascii_lowercase();
    if !["close", "closes", "closed", "fix", "fixes", "fixed", "resolve", "resolves", "resolved"].contains(&word.as_str()) {
        return None;
    }
    after_blanks(s[end..].strip_prefix(':').unwrap_or(&s[end..]))
}

/// A leading `#<digits>` that ends at a word boundary, and what follows it.
fn leading_ref(s: &str) -> Option<(&str, &str)> {
    let digits = s.strip_prefix('#')?;
    let end = digits.find(|c: char| !c.is_ascii_digit()).unwrap_or(digits.len());
    let (n, rest) = digits.split_at(end);
    let bounded = !rest.starts_with(|c: char| c.is_ascii_alphanumeric() || c == '_');
    (!n.is_empty() && bounded).then_some((n, rest))
}

/// The next number of a closing line's list: past a comma or `and`, and a
/// repeated keyword if there is one.
fn next_ref(s: &str) -> Option<(&str, &str)> {
    let t = s.trim_start_matches([' ', '\t']);
    let t = match t.strip_prefix(',') {
        Some(after) => {
            let after = after.trim_start_matches([' ', '\t']);
            after_word(after, "and").unwrap_or(after)
        }
        // With no comma, only an `and` set off by blanks goes on.
        None => after_word(after_blanks(s)?, "and")?,
    };
    leading_ref(after_keyword(t).unwrap_or(t))
}

/// The numbers one PR-body line closes: a closing keyword opening the line,
/// its `#<n>`, then any more joined by a comma or `and`. What follows the last
/// number is ignored. `implement-spec/frontier_fetch.py`'s `_CLOSES` reads the
/// same grammar; a change to one is a change to both.
fn closed_numbers(line: &str) -> Vec<String> {
    let mut found = Vec::new();
    let mut next = after_keyword(line.trim_start_matches([' ', '\t'])).and_then(leading_ref);
    while let Some((n, rest)) = next {
        found.push(n.to_string());
        next = next_ref(rest);
    }
    found
}

/// The ticket numbers whose PR merged into `spec-<p>`: each merged PR's
/// closing lines (`closed_numbers`), as `frontier_fetch.py`'s `fetch_landed`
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
    Ok(bodies.lines().flat_map(closed_numbers).collect())
}

/// GitHub's own dependency edges of `n`, open and closed, every page:
/// `(blocker, is open)`, the blocker `<n>` in this repo and `owner/name#<n>` in
/// another. A closed blocker whose repo cannot be read is met and left out; any
/// other row that cannot be read is an `Err`. `common/tracker.py`'s
/// `native_edges` answers the same.
fn native_edges(slug: &str, n: &str) -> Result<Vec<(String, bool)>, String> {
    let bad = |why: String| format!("could not read #{n}'s blockers from GitHub{why}");
    let path = format!("repos/{slug}/issues/{n}/dependencies/blocked_by?per_page=100");
    let text = quiet_stdout_bounded("gh", &["api", "--paginate", "--slurp", &path], gh_query_timeout())?.ok_or_else(|| bad(String::new()))?;
    let pages: Vec<Vec<Value>> = serde_json::from_str(&text).map_err(|e| bad(format!(": {e}")))?;
    let mut edges = Vec::new();
    for row in pages.iter().flatten() {
        let number = row["number"].as_u64().ok_or_else(|| bad(": a row has no number".to_string()))?;
        let open = match row["state"].as_str() {
            Some("open") => true,
            Some("closed") => false,
            _ => return Err(bad(format!(": #{number} has no readable state"))),
        };
        match row["repository_url"].as_str().and_then(|u| u.split_once("/repos/")) {
            Some((_, repo)) if repo == slug => edges.push((number.to_string(), open)),
            Some((_, repo)) if repo.split('/').filter(|p| !p.is_empty()).count() == 2 => edges.push((format!("{repo}#{number}"), open)),
            _ if !open => {}
            _ => return Err(bad(format!(": #{number} has no readable repo"))),
        }
    }
    Ok(edges)
}

/// The open issues that block `n`: GitHub's own dependency edges, and each
/// `#<m>` its declared `Blocked by` names that is open now. A cross-repo
/// `owner/repo#<m>` there is answered by the native edge to that same issue,
/// and one no edge answers is unresolved. A blocker that is another ticket of
/// this clump, or that landed on the slice's integration branch, is met. Any
/// read that fails is an `Err`, and so is a declaration that cannot be told apart from
/// another: a blocker nobody could read is not "none". A blocker in another
/// repo is returned as `owner/name#<n>`, never matched against a bare number.
pub(crate) fn open_blockers(slug: &str, n: &str, body: Option<&str>, clump: &[String], landed: &[String]) -> Result<Vec<String>, Refusal> {
    let edges = native_edges(slug, n).map_err(Refusal::read)?;
    let mut open: Vec<String> = edges.iter().filter(|(_, is_open)| *is_open).map(|(b, _)| b.clone()).collect();
    let refs = match body.map(declared_blockers) {
        Some(Declared::Text(t)) => match section_blockers(&t, slug) {
            SectionBlockers::Refs(r) => r,
            SectionBlockers::None => Vec::new(),
            SectionBlockers::Unreadable(why) => {
                return Err(Refusal::answer(format!("#{n}: {why}, so its blockers are unresolved, not none")))
            }
        },
        Some(Declared::Ambiguous) => return Err(Refusal::answer(format!("#{n} declares its blockers more than once, so which is its own cannot be told; leave one `Blocked by`"))),
        Some(Declared::Silent) | None => Vec::new(),
    };
    for r in refs {
        if r.contains('#') {
            // An open edge is in `open` already, and a closed one is met.
            // GitHub's owner and repo names ignore case.
            if !edges.iter().any(|(b, _)| b.eq_ignore_ascii_case(&r)) {
                return Err(Refusal::answer(format!("#{n}: its `Blocked by` names {r} with no native edge to answer it, so its blockers are unresolved, not none")));
            }
            continue;
        }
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

    /// `closed_numbers` and `implement-spec/frontier_fetch.py`'s `_CLOSES` read
    /// one grammar: both run this table.
    #[test]
    fn closing_lines_match_the_shared_table() {
        let table: Value = serde_json::from_str(include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../implement-spec/closing_line_cases.json"))).unwrap();
        for case in table.as_array().unwrap() {
            let body = case["body"].as_str().unwrap();
            let got: Vec<u64> = body.lines().flat_map(closed_numbers).map(|n| n.parse().unwrap()).collect();
            let want: Vec<u64> = case["closed"].as_array().unwrap().iter().map(|n| n.as_u64().unwrap()).collect();
            assert_eq!(got, want, "{body:?}");
        }
    }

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
