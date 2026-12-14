//! How the names of the files a removal would lose are shown: capped,
//! collapsed to their nested worktree, or summarised by directory.

use std::path::Path;

pub const NAMES_SHOWN: usize = 5;

/// `names`, relative to `wt`, with every file under a nested git worktree
/// replaced by that directory once, as `dir/`: a verification subagent's
/// checkout is one fact, not thousands. The outermost `.git` wins. A bare
/// `.git` stat, not `is_worktree_root`'s `git rev-parse` per directory: this
/// runs on every prefix of every scratch file, and a wrong guess only
/// changes how a name is shown, never whether it blocks.
pub fn collapse_nested_worktrees(wt: &str, names: &[String]) -> Vec<String> {
    let mut seen = std::collections::HashSet::new();
    let mut out = Vec::new();
    for name in names {
        let parts: Vec<&str> = name.split('/').collect();
        let nested = (1..parts.len()).map(|n| parts[..n].join("/")).find(|dir| Path::new(wt).join(dir).join(".git").exists());
        let shown = nested.map_or_else(|| name.clone(), |dir| format!("{dir}/"));
        if seen.insert(shown.clone()) {
            out.push(shown);
        }
    }
    out
}

/// A kind of file a removal would lose, as the refusal and the dry run's
/// blocker lines name it. An enum, not a string, so a new call site cannot
/// misspell `Ignored` into the first-names branch.
#[derive(Clone, Copy)]
pub enum DirtyKind {
    Modified,
    Untracked,
    Ignored,
    Scratch,
}

impl DirtyKind {
    pub fn label(self) -> &'static str {
        match self {
            DirtyKind::Modified => "modified",
            DirtyKind::Untracked => "untracked",
            DirtyKind::Ignored => "ignored",
            DirtyKind::Scratch => "scratch",
        }
    }
}

/// How the refusal and the dry run's blocker lines show the `names` of one
/// `kind` of dirty file: the first `NAMES_SHOWN`, except ignored ones, which
/// past that many are summarised (`by_directory`). No wildcard arm, so a new
/// kind must answer this before it compiles.
pub fn names_shown(kind: DirtyKind, names: &[String]) -> String {
    match kind {
        DirtyKind::Ignored if names.len() > NAMES_SHOWN => by_directory(names),
        DirtyKind::Ignored => names.join(", "),
        DirtyKind::Modified | DirtyKind::Untracked | DirtyKind::Scratch => first_names(names),
    }
}

/// How many example names `by_directory` prints.
const EXAMPLES: usize = 3;

/// `names` as their `NAMES_SHOWN` fullest top-level directories with counts,
/// and `EXAMPLES` of them, one per directory where there are enough. The
/// caller prints the total. Bracketed, so the names that follow in
/// `dirty_text` do not read as more examples.
fn by_directory(names: &[String]) -> String {
    let mut groups = std::collections::BTreeMap::<&str, Vec<&str>>::new();
    for name in names {
        let top = name.find('/').map_or("./", |i| &name[..=i]);
        groups.entry(top).or_default().push(name);
    }
    let mut groups: Vec<_> = groups.into_iter().collect();
    groups.sort_by_key(|(_, held)| std::cmp::Reverse(held.len()));
    let top: Vec<String> = groups.iter().take(NAMES_SHOWN).map(|(dir, held)| format!("{dir} {}", held.len())).collect();
    let more = match groups.len().saturating_sub(NAMES_SHOWN) {
        0 => String::new(),
        1 => " and 1 more directory".to_string(),
        n => format!(" and {n} more directories"),
    };
    let firsts = groups.iter().map(|(_, held)| held[0]);
    let rest = groups.iter().flat_map(|(_, held)| &held[1..]).copied();
    let examples: Vec<&str> = firsts.chain(rest).take(EXAMPLES).collect();
    format!("[in {}{more}; e.g. {}]", top.join(", "), examples.join(", "))
}

/// The first `NAMES_SHOWN` names, comma-separated, then "and <n> more".
pub fn first_names(names: &[String]) -> String {
    let shown = names[..names.len().min(NAMES_SHOWN)].join(", ");
    match names.len().saturating_sub(NAMES_SHOWN) {
        0 => shown,
        more => format!("{shown} and {more} more"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn names(n: usize) -> Vec<String> {
        (1..=n).map(|i| format!("f{i}")).collect()
    }

    #[test]
    fn names_shown_caps_names_and_summarises_ignored_by_directory() {
        let seven = names(NAMES_SHOWN + 2);
        for kind in [DirtyKind::Modified, DirtyKind::Untracked, DirtyKind::Scratch] {
            assert_eq!(names_shown(kind, &seven), "f1, f2, f3, f4, f5 and 2 more", "{}", kind.label());
        }
        // Few enough to read: every ignored name.
        assert_eq!(names_shown(DirtyKind::Ignored, &seven[..NAMES_SHOWN]), "f1, f2, f3, f4, f5");
        // More: the top directories by count, then an example from each.
        let bulk: Vec<String> = ["a/1", "a/deep/2", "b/1", "b/2", "b/3", "c/1", "d/1", "e/1", "f/1", "note"]
            .map(String::from)
            .to_vec();
        assert_eq!(
            names_shown(DirtyKind::Ignored, &bulk),
            "[in b/ 3, a/ 2, ./ 1, c/ 1, d/ 1 and 2 more directories; e.g. b/1, a/1, note]"
        );
        // One directory holding everything still gets a few examples.
        let one: Vec<String> = (1..=3206).map(|i| format!("e2e-artifacts/{i}")).collect();
        assert_eq!(
            names_shown(DirtyKind::Ignored, &one),
            "[in e2e-artifacts/ 3206; e.g. e2e-artifacts/1, e2e-artifacts/2, e2e-artifacts/3]"
        );
    }
}
