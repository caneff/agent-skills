//! What a ticket body's text declares, read the way
//! `body_grammar.py` reads it: quotation skipped, headings, the
//! `Blocked by` declaration and bare `#<n>` references.

/// Fenced, indented and blockquoted lines are quotation, never a ticket's own
/// declaration. A port of `body_grammar.py`'s `visible()`: a
/// change to one is a change to both.
pub fn visible_lines(body: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut fence: Option<(char, usize)> = None;
    for line in body.lines() {
        let t = line.trim_start_matches(' ');
        let indent = line.len() - t.len();
        let run = |c: char| t.chars().take_while(|x| *x == c).count();
        let marker = if indent <= 3 { ['`', '~'].into_iter().find(|c| run(*c) >= 3).map(|c| (c, run(c))) } else { None };
        match (fence, marker) {
            (None, Some(m)) => fence = Some(m),
            (None, None) => {
                let quoted = line.starts_with("    ") || line.starts_with('\t') || (indent <= 3 && t.starts_with('>'));
                if !quoted {
                    out.push(line);
                }
            }
            // A closer carries no info string and is at least as long.
            (Some((c, n)), Some((mc, mn))) if mc == c && mn >= n && t[mn..].trim().is_empty() => fence = None,
            (Some(_), _) => {}
        }
    }
    out
}

/// An ATX heading (up to three spaces of indent): its text, else `None`.
pub fn heading_text(line: &str) -> Option<&str> {
    let t = line.trim_start_matches(' ');
    let hashes = t.chars().take_while(|c| *c == '#').count();
    ((line.len() - t.len()) <= 3 && (1..=6).contains(&hashes) && t[hashes..].starts_with([' ', '\t']) && !t[hashes..].trim().is_empty())
        .then(|| t[hashes..].trim())
}

/// The rest of an inline `Blocked by: ...` / `**Blocked by:** ...` line.
fn inline_blocked_by(line: &str) -> Option<String> {
    let t = line.trim_start_matches(' ');
    if line.len() - t.len() > 3 || t.starts_with('\t') {
        return None;
    }
    let skip = |s: &'static str, t: &str| -> String { t.trim_start_matches(|c: char| s.contains(c)).to_string() };
    let mut rest = t.strip_prefix("**").or_else(|| t.strip_prefix("__")).or_else(|| t.strip_prefix(['*', '_'])).unwrap_or(t).trim_start_matches([' ', '\t']).to_string();
    let lower = rest.to_lowercase();
    if !lower.starts_with("blocked by") {
        return None;
    }
    rest = rest["blocked by".len()..].to_string();
    rest = skip(" \t:*_", &rest);
    Some(rest.trim().to_string())
}

/// What a ticket's body declares about its blockers.
#[derive(Debug, PartialEq)]
pub enum Declared {
    /// No `Blocked by` of any form: silence, not "none".
    Silent,
    /// More than one declaration: which is the ticket's own cannot be told.
    Ambiguous,
    /// The one declaration's text.
    Text(String),
}

/// `body_grammar.py`'s `blocked_by_section`, ported: the lines
/// under a `## Blocked by` heading up to the next heading, or the rest of an
/// inline `Blocked by:` line in the preamble. A change to one is a change to
/// both.
pub fn declared_blockers(body: &str) -> Declared {
    let lines = visible_lines(body);
    let mut answers: Vec<String> = Vec::new();
    for (i, l) in lines.iter().enumerate() {
        if heading_text(l).is_some_and(|h| h.trim_end_matches(':').trim().eq_ignore_ascii_case("blocked by")) {
            let section: Vec<&str> = lines[i + 1..].iter().copied().take_while(|r| heading_text(r).is_none()).collect();
            answers.push(section.join("\n").trim().to_string());
        }
    }
    for l in &lines {
        if heading_text(l).is_some() {
            break;
        }
        if let Some(text) = inline_blocked_by(l) {
            answers.push(text);
        }
    }
    match answers.len() {
        0 => Declared::Silent,
        1 => Declared::Text(answers.remove(0)),
        _ => Declared::Ambiguous,
    }
}

/// The bare `#<n>` references in a declaration's text: not `a/b#7`, not
/// inside a word.
pub fn bare_refs(text: &str) -> Vec<String> {
    let mut refs: Vec<String> = Vec::new();
    let bytes = text.as_bytes();
    for (i, b) in bytes.iter().enumerate() {
        if *b != b'#' {
            continue;
        }
        let prev_ok = i == 0 || !(bytes[i - 1].is_ascii_alphanumeric() || matches!(bytes[i - 1], b'_' | b'/' | b'#' | b'-'));
        let digits: String = text[i + 1..].chars().take_while(char::is_ascii_digit).collect();
        if prev_ok && !digits.is_empty() && !refs.contains(&digits) {
            refs.push(digits);
        }
    }
    refs
}

/// The cross-repo `owner/repo#<n>` references in a declaration's text, as
/// written. A port of `body_grammar.py`'s `_FOREIGN`.
fn foreign_refs(text: &str) -> Vec<String> {
    let name = |c: char| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-');
    let mut refs: Vec<String> = Vec::new();
    let mut from = 0; // past the last reference: one never overlaps the next
    for (hash, _) in text.match_indices('#') {
        let before = &text[from..hash];
        let Some((left, repo)) = before.rsplit_once('/') else { continue };
        let owner = &left[left.trim_end_matches(name).len()..];
        let digits = text[hash + 1..].chars().take_while(char::is_ascii_digit).count();
        if owner.is_empty() || repo.is_empty() || !repo.chars().all(name) || digits == 0 {
            continue;
        }
        from = hash + 1 + digits;
        let found = format!("{owner}/{repo}{}", &text[hash..from]);
        if !refs.contains(&found) {
            refs.push(found);
        }
    }
    refs
}

/// What a `Blocked by` declaration's text says, as `body_grammar.py`'s
/// `section_blockers` answers it: the references it names (each bare `#<n>` as
/// `<n>`, then each cross-repo `owner/repo#<n>` as written), none, or nothing
/// this grammar can read (empty, or prose such as `TBD`). A cross-repo form
/// naming `slug`, the ticket's own repo, in any case is its number. A change to
/// one is a change to both.
#[derive(Debug, PartialEq)]
pub enum SectionBlockers {
    Refs(Vec<String>),
    None,
    Unreadable(&'static str),
}

pub fn section_blockers(text: &str, slug: &str) -> SectionBlockers {
    if text.is_empty() {
        return SectionBlockers::Unreadable("its `Blocked by` states nothing");
    }
    let mut refs = bare_refs(text);
    for r in foreign_refs(text) {
        let r = match r.split_once('#') {
            Some((repo, number)) if repo.eq_ignore_ascii_case(slug) => number.to_string(),
            _ => r,
        };
        if !refs.contains(&r) {
            refs.push(r);
        }
    }
    if !refs.is_empty() {
        return SectionBlockers::Refs(refs);
    }
    let t = text.trim_start_matches(|c: char| c == '-' || c == '*' || c.is_whitespace());
    let is_none = t.get(..4).is_some_and(|w| w.eq_ignore_ascii_case("none"))
        && !t[4..].starts_with(|c: char| c.is_alphanumeric() || c == '_');
    if is_none {
        SectionBlockers::None
    } else {
        SectionBlockers::Unreadable("its `Blocked by` names no `#<n>` or `owner/repo#<n>` and does not say None")
    }
}

#[cfg(test)]
mod section_tests {
    use super::*;

    #[test]
    fn section_answers_match_body_grammar() {
        assert_eq!(section_blockers("- #7\n- #8", "own/repo"), SectionBlockers::Refs(vec!["7".into(), "8".into()]));
        assert_eq!(section_blockers("- None \u{2014} can start immediately.", "own/repo"), SectionBlockers::None);
        assert!(matches!(section_blockers("TBD", "own/repo"), SectionBlockers::Unreadable(_)));
        let refs = |text: &str, want: &[&str]| assert_eq!(section_blockers(text, "own/repo"), SectionBlockers::Refs(want.iter().map(|r| r.to_string()).collect()), "{text}");
        refs("- other/repo#7", &["other/repo#7"]);
        refs("- other/repo#8\n- #7", &["7", "other/repo#8"]);
        refs("- o/r#7, o/r#7 and o.x/r-2_y#8.", &["o/r#7", "o.x/r-2_y#8"]);
        refs("- Own/Repo#8\n- #7\n- own/repo#7", &["7", "8"]);
        refs("see github.com/o/r#7", &["o/r#7"]);
        assert!(matches!(section_blockers("- repo#7, /r#7, o/#7, o/r#x", "own/repo"), SectionBlockers::Unreadable(_)));
        assert!(matches!(section_blockers("", "own/repo"), SectionBlockers::Unreadable(_)));
        assert!(matches!(section_blockers("Nonexistent", "own/repo"), SectionBlockers::Unreadable(_)));
    }
}
