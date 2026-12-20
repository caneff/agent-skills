//! Where the workspace branches from: parent, spec, slice and the
//! integration branch.

mod blockers;

use super::*;
pub(crate) use blockers::*;

/// Where a dispatch's workspace branches from.
pub(crate) enum Base {
    /// `origin/<default>`, the base of an ordinary dispatch. A spec run
    /// lands here only with one slice, which is what it prints.
    Default,
    /// A spec run with more than one slice: its workspace branch `spec-<n>`
    /// is the integration branch, `created` here off `origin/<default>` and
    /// pushed, or found on origin already and reused from there unmoved.
    Integration { created: bool },
    /// A slice of spec `#<spec>`, whose `origin/spec-<spec>` exists: it
    /// branches from there and lands there.
    Slice { spec: String },
}

/// What a slice's worker is told beyond `/implement`'s own text: the base
/// for everything it would otherwise point at the default branch.
pub(crate) fn slice_note(spec: &str) -> String {
    format!(
        " -- Slice of spec #{spec}: your base is spec-{spec}, never the default branch: merge origin/spec-{spec} in, \
run what python3 ~/.agents/skills/implement/selector_check.py command --root . --slice --base origin/spec-{spec} prints as your one suite run \
(it prints none in a repo that declares its CI runs the seam), as any ticket does, open the PR with python3 ~/.agents/skills/implement/pr_tail.py --title <title> --ticket <n>, which opens it into spec-{spec}; \
a slice runs no review wave, since the spec is reviewed once on spec-{spec}."
    )
}

/// Records `spec-<spec>` as the base of the slice's `branch`, in the primary
/// checkout's config; the branch need not exist yet.
pub(crate) fn record_base(primary: &str, branch: &str, spec: &str) -> std::io::Result<CommandOutput> {
    run_timeout("git", &["-C", primary, "config", &format!("branch.{branch}.base"), &format!("spec-{spec}")], git_query_timeout())
}

/// How many slices spec `#<n>` has: its sub-issues, open or closed, the
/// links `/to-tickets` makes. A read that fails refuses: an unread count is
/// not "one slice".
pub(crate) fn slice_count(slug: &str, n: &str) -> Result<u64, String> {
    let out = quiet_stdout_bounded(
        "gh",
        &["issue", "view", n, "--repo", slug, "--json", "subIssuesSummary", "-q", ".subIssuesSummary.total"],
        gh_query_timeout(),
    )?;
    let text = out.ok_or_else(|| format!("cannot read the slices of #{n} (gh issue view --json subIssuesSummary failed)"))?;
    text.trim().parse().map_err(|_| format!("cannot read the slices of #{n}: gh answered {text:?}, not a count"))
}

/// The open slices of spec `#<n>` labelled needs-info, by number: its
/// sub-issues, and an unlinked ticket whose body parent line names it, as
/// `drain` reads them (#2335). A read that fails, a row missing a field, or a
/// sub-issue listing that is not the `total` rows the spec counts is an `Err`:
/// a slice nobody could read is not a slice that waits on nothing.
pub(crate) fn needs_info_slices(slug: &str, n: &str, total: u64) -> Result<Vec<u64>, String> {
    let fail = |why: String| format!("cannot read the slices' labels of #{n}: {why}");
    let spec: u64 = n.parse().map_err(|_| fail(format!("{n:?} is not an issue number")))?;
    let rows = |path: String| -> Result<Vec<Value>, String> {
        let fail_read = |why: String| fail(format!("{why}, reading {path}"));
        let out = quiet_stdout_bounded("gh", &["api", "--paginate", "--slurp", &path], gh_query_timeout())
            .map_err(fail_read)?
            .ok_or_else(|| fail_read("gh api failed".into()))?;
        let pages: Vec<Vec<Value>> = serde_json::from_str(&out).map_err(|e| fail_read(format!("gh answered something other than pages of issues ({e})")))?;
        // An empty listing is one empty page, so no page at all is no answer.
        if pages.is_empty() {
            return Err(fail_read("gh answered no page".into()));
        }
        Ok(pages.into_iter().flatten().collect())
    };
    let linked = rows(format!("repos/{slug}/issues/{n}/sub_issues"))?;
    if linked.len() as u64 != total {
        return Err(fail(format!("gh listed {} sub-issues where the spec counts {total}", linked.len())));
    }
    let mut held = Vec::new();
    let mut seen = Vec::new();
    for row in &linked {
        let (Some(number), Some(state), Some(labels)) = (row["number"].as_u64(), row["state"].as_str(), row["labels"].as_array()) else {
            return Err(fail(format!("a sub-issue with no number, state or labels: {row}")));
        };
        seen.push(number);
        if state == "open" && labels.iter().any(|l| l["name"].as_str() == Some("needs-info")) {
            held.push(number);
        }
    }
    for row in rows(format!("repos/{slug}/issues?state=open&per_page=100&labels=needs-info"))? {
        // The issues endpoint lists PRs too, and a PR is no slice.
        if !row["pull_request"].is_null() {
            continue;
        }
        // A null body is GitHub's empty one; a row with no body key is not.
        let (Some(number), Some(body)) = (row["number"].as_u64(), row.get("body").filter(|b| b.is_string() || b.is_null())) else {
            return Err(fail(format!("a needs-info issue with no number or body: {row}")));
        };
        if seen.contains(&number) || !matches!(body_parent(body.as_str().unwrap_or(""), slug), BodyParent::Here(p) if p == spec) {
            continue;
        }
        // The sub-issue link outranks the body line, as in frontier.py.
        if parent_of(slug, &number.to_string()).map_err(fail)?.is_none_or(|p| p == n) {
            held.push(number);
        }
    }
    held.sort_unstable();
    Ok(held)
}

/// Whether `origin/<branch>` exists, as of this run's fetch.
pub(crate) fn remote_branch_exists(primary: &str, branch: &str) -> Result<bool, String> {
    quiet_ok_bounded("git", &["-C", primary, "show-ref", "-q", "--verify", &format!("refs/remotes/origin/{branch}")], git_query_timeout())
}

/// The GitHub `owner/name` of `primary`'s origin.
pub(crate) fn github_slug(primary: &str) -> Result<String, ExitCode> {
    let slug = git_origin::origin_slug_timeout(Path::new(primary), git_query_timeout()).map_err(die)?.unwrap_or_default();
    if !valid_slug(&slug) {
        return Err(die(format!("origin in {primary} names no GitHub owner/name")));
    }
    Ok(slug)
}

pub(crate) fn fetch_origin(primary: &str) -> Result<(), ExitCode> {
    let bound = fetch_timeout();
    if !quiet_ok_timeout("git", &["-C", primary, "fetch", "-q", "--prune", "origin"], bound) {
        return Err(die(format!("git fetch failed or exceeded its {bound:?} bound in {primary}")));
    }
    Ok(())
}

/// The slice count of spec `#<n>`, never zero.
pub(crate) fn required_slice_count(slug: &str, n: &str) -> Result<u64, String> {
    match slice_count(slug, n)? {
        // A spec is labelled when /to-tickets slices it, so no sub-issue
        // means slices it never linked, not a spec with none.
        0 => Err(format!(
            "#{n} has no sub-issues; run /to-tickets to slice it, or link slices already filed (gh issue edit {n} --repo {slug} --add-sub-issue <slice>), and dispatch again"
        )),
        slices => Ok(slices),
    }
}

/// What a spec of `slices` slices builds on, as of this run's fetch: the
/// `branch` already on origin, a new one for more than one slice, else the
/// default branch.
pub(crate) fn integration_base(primary: &str, branch: &str, slices: u64) -> Result<Base, String> {
    Ok(if remote_branch_exists(primary, branch)? {
        Base::Integration { created: false }
    } else if slices > 1 {
        Base::Integration { created: true }
    } else {
        Base::Default
    })
}

/// Pushes `src` to origin as `branch`. A plain push, never forced: a branch
/// someone pushed since the fetch is refused here rather than overwritten.
pub(crate) fn push_integration_branch(primary: &str, src: &str, branch: &str, timeout: Duration) -> std::io::Result<CommandOutput> {
    run_timeout("git", &["-C", primary, "push", "-q", "origin", &format!("{src}:refs/heads/{branch}")], timeout)
}

/// The line that says what a spec run's integration branch is.
pub(crate) fn integration_line(branch: &str, base: &Base) -> Option<String> {
    match base {
        Base::Integration { created } => Some(format!("integration branch: {branch} ({})", if *created { "created" } else { "reused" })),
        Base::Default => Some("integration branch: none (1 slice)".to_string()),
        Base::Slice { .. } => None,
    }
}

/// `--spec <n> --branch-only`: leaves spec `#<n>`'s integration branch on
/// origin as a spec dispatch would, and does nothing else.
pub(crate) fn branch_step(repo: &str, n: &str) -> Result<(), ExitCode> {
    let listing = worktree::list_timeout(repo, git_query_timeout()).map_err(die)?;
    let primary = listing.primary().to_string();
    let slug = github_slug(&primary)?;
    let issue = match lane::issue_state::read_timeout(&slug, n, gh_query_timeout()) {
        Ok(Some(issue)) if issue.state == "OPEN" => issue,
        Ok(_) => return Err(die(format!("#{n} is not an open issue"))),
        Err(e) => return Err(die_read_failed(e)),
    };
    if !issue.has_label("spec") {
        return Err(die(format!("#{n} is not labelled spec")));
    }
    let slices = required_slice_count(&slug, n).map_err(die)?;
    fetch_origin(&primary)?;
    let branch = format!("spec-{n}");
    let base = integration_base(&primary, &branch, slices).map_err(die)?;
    if let Base::Integration { created: true } = base {
        let default = git_origin::default_branch_timeout(Path::new(&primary), git_query_timeout()).map_err(die)?;
        match push_integration_branch(&primary, &format!("refs/remotes/origin/{default}"), &branch, fetch_timeout()) {
            Ok(o) if o.success => {}
            Ok(o) => return Err(die(format!("pushing the integration branch failed: {}", o.combined))),
            Err(e) => return Err(die(format!("pushing the integration branch failed: {e}"))),
        }
    }
    if let Some(line) = integration_line(&branch, &base) {
        safe_println!("{line}");
    }
    Ok(())
}

/// The parent issue of `#<n>` by the sub-issue link, `None` for gh's own 404
/// (no parent). Any other failure refuses: a call that did not answer is not
/// an answer of "no parent".
pub(crate) fn parent_of(slug: &str, n: &str) -> Result<Option<String>, String> {
    let out = run_timeout("gh", &["api", &format!("repos/{slug}/issues/{n}/parent"), "--jq", ".number"], gh_query_timeout())
        .map_err(|e| format!("cannot read the parent of #{n}: {e}"))?;
    let text = out.combined.trim();
    match out.success {
        true if !text.is_empty() && text.chars().all(|c| c.is_ascii_digit()) => Ok(Some(text.to_string())),
        true => Err(format!("cannot read the parent of #{n}: gh answered {text:?}, not an issue number")),
        false if text.contains("(HTTP 404)") => Ok(None),
        false => Err(format!("cannot read the parent of #{n}: {text}")),
    }
}

/// What a ticket body's parent line says.
pub(crate) enum BodyParent {
    /// No issue is declared as a parent.
    Absent,
    /// An issue is declared, none this reader can place in this repo.
    Unresolved,
    /// This repo's issue of this number.
    Here(u64),
}

/// The parent issue a ticket body declares, the way `/to-tickets` writes one:
/// a `Part of #<n>` line, a `Part of` line linking this repo's issue, or a
/// `#<n>` or such link under a `Parent` heading. Quoted lines are skipped.
///
/// `Here` is the number `body_grammar.py`'s `_parent_number`
/// returns: a change to one is a change to both. The other two split
/// differently from its `None` and its raise: an empty or prose `Parent`
/// section is `Absent` here and raises there, and a prose `Part of` line
/// mentioning a `#<n>` is `Unresolved` here and `None` there.
pub(crate) fn body_parent(body: &str, slug: &str) -> BodyParent {
    let leading_number = |s: &str| -> Option<u64> {
        let end = s.find(|c: char| !c.is_ascii_digit()).unwrap_or(s.len());
        let word_ends = !s[end..].starts_with(|c: char| c.is_alphanumeric() || c == '_');
        s[..end].parse().ok().filter(|_| word_ends)
    };
    let link = format!("https://github.com/{slug}/issues/").to_ascii_lowercase();
    let (mut in_parent, mut unresolved) = (false, false);
    for line in visible_lines(body) {
        let t = line.trim_start_matches(' ');
        let lower = t.to_ascii_lowercase();
        let part = line.len() - t.len() <= 3
            && lower.strip_prefix("part of").is_some_and(|r| !r.starts_with(|c: char| c.is_alphanumeric() || c == '_'));
        if part {
            let rest = &t["part of".len()..];
            let spaced = rest.trim_start();
            if let Some(n) = spaced.strip_prefix('#').filter(|_| spaced.len() < rest.len()).and_then(leading_number) {
                return BodyParent::Here(n);
            }
        }
        if let Some(heading) = heading_text(line) {
            in_parent = heading.eq_ignore_ascii_case("parent");
            continue;
        }
        if !part && !in_parent {
            continue;
        }
        if let Some(n) = lower.match_indices(&link).find_map(|(i, _)| leading_number(&lower[i + link.len()..])) {
            return BodyParent::Here(n);
        }
        if in_parent {
            if let Some(n) = bare_refs(&without_links(t)).first().and_then(|r| r.parse().ok()) {
                return BodyParent::Here(n);
            }
        }
        let names_issue = |sep: &str| t.match_indices(sep).any(|(i, _)| t[i + sep.len()..].starts_with(|c: char| c.is_ascii_digit()));
        unresolved |= names_issue("#") || names_issue("/issues/");
    }
    if unresolved { BodyParent::Unresolved } else { BodyParent::Absent }
}

/// `line` less its Markdown links and bare URLs, whose `#<n>` is not a
/// reference of the line's own.
pub(crate) fn without_links(line: &str) -> String {
    let mut text = line.to_string();
    while let Some((open, mid)) = text.find("](").and_then(|mid| text[..mid].rfind('[').map(|open| (open, mid))) {
        let Some(close) = text[mid..].find(')') else { break };
        text.replace_range(open..=mid + close, " ");
    }
    text.split_whitespace().map(|w| w.find("http://").or_else(|| w.find("https://")).map_or(w, |i| &w[..i])).collect::<Vec<_>>().join(" ")
}

/// A plain dispatch's base: `Slice` when every ticket's spec parent has an
/// integration branch on origin, `Default` when none does, refused when the
/// clump is split between bases. No `origin/spec-*` at all means no ticket
/// can be a slice of one, so the parent is never asked for.
pub(crate) fn slice_base(primary: &str, slug: &str, ns: &[String]) -> Result<Base, String> {
    let refs = stdout_bounded("git", &["-C", primary, "for-each-ref", "--format=%(refname:strip=3)", "refs/remotes/origin/spec-*"], git_query_timeout())?;
    let integration: Vec<&str> = refs.lines().collect();
    if integration.is_empty() {
        return Ok(Base::Default);
    }
    let mut bases: Vec<Option<String>> = Vec::new();
    for n in ns {
        let parent = match parent_of(slug, n)? {
            Some(p) => Some(p),
            None => {
                // frontier.py reads a body's parent line as a slice too; a
                // slice declared only there would be built off the default
                // branch here, so it refuses instead of guessing.
                let body = lane::issue_state::body_timeout(slug, n, gh_query_timeout())?
                    .ok_or_else(|| format!("cannot read the body of #{n} to check it names no parent"))?;
                if !matches!(body_parent(&body, slug), BodyParent::Absent) {
                    return Err(format!(
                        "#{n} names a parent in its body but has no sub-issue link; link it (gh issue edit <parent> --repo {slug} --add-sub-issue {n}) and dispatch again"
                    ));
                }
                None
            }
        };
        bases.push(parent.filter(|p| integration.contains(&format!("spec-{p}").as_str())));
    }
    if bases.windows(2).any(|w| w[0] != w[1]) {
        let each: Vec<String> =
            ns.iter().zip(&bases).map(|(n, b)| format!("#{n} on {}", b.as_ref().map_or("the default branch".to_string(), |p| format!("spec-{p}")))).collect();
        return Err(format!("a clump builds on one base: {}", each.join(", ")));
    }
    Ok(match bases.into_iter().next().flatten() {
        Some(spec) => Base::Slice { spec },
        None => Base::Default,
    })
}
