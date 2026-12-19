//! The text of the hook wrappers the lane installs, and how an installed one is recognised.

use super::pre_commit::is_stale_lane_wrapper;

/// What the lane installs as a hook slot (`pre-commit`, `pre-push`). Never a
/// substring or a text match on the *foreign* hook it replaces (a hook that
/// only echoed the guard's name, called it on an unreachable branch, or
/// suppressed its exit with `|| true` all read as "invokes the guard" under
/// a substring check). The wrapper runs whatever it displaced first —
/// preserving that hook's own behavior — then always runs the guard itself,
/// outside the displaced hook's own text, so nothing in that text can
/// suppress the guard's exit code. Ownership of the slot is byte-identity
/// with this exact text — never a marker or any other text match on the
/// *current* file either: a marker-based check reopens that very hole,
/// since a foreign hook that merely carries the marker phrase in a comment
/// would then read as "ours" and skip the takeover — the guard installs
/// nowhere and never runs. A stale prior version of this text (from an
/// earlier build of the lane) is therefore foreign too and gets displaced
/// like any other hook, except the build before #2499, whose code
/// `legacy_hook_wrapper` keeps: displaced, it would run `<slot>.foreign`,
/// itself. Any older text is displaced harmlessly, since the earliest
/// pre-commit wrapper's only body was `exec ".../commit-identity-guard"`. Both hook slots share this one wrapper
/// shape — the guard name and the foreign-displacement name are its only
/// per-slot parameters, plus `buffer_stdin` for pre-push. A `pre-push`
/// hook's ref list arrives on stdin, not in `"$@"` (git pre-push protocol)
/// — sharing that one stream naively between a displaced foreign hook and
/// the guard means a foreign hook that reads stdin (a real check, not only
/// a spoof) drains it before the guard ever sees a line, and the guard's
/// empty `while read` then exits 0 having refused nothing (verified with a
/// stdin-reading foreign hook: the guard saw 0 refs). `buffer_stdin` copies
/// stdin to a temp file first and feeds that file to both, so draining one
/// read cannot starve the other. `pre-commit` never gets this treatment: git
/// does not feed it anything on stdin, and reading stdin there risks hanging
/// an interactive `git commit` on the open terminal — so its wrapper, and
/// its exec of the guard, stay the original two-argument-free shape
/// (its code changed only in how the displaced hook is run, #2499, which is
/// why `legacy_hook_wrapper` exists; it matters for `is_ours` below
/// on an already-dispatched repo).
pub(crate) fn hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    let run_foreign = RUN_FOREIGN.replace("FOREIGN", foreign_name);
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009). The ref list this hook receives arrives on stdin (#1006): buffered to a temp file first so a foreign hook that reads it cannot starve the guard of it. Never `exec`s the guard here (unlike the pre-commit branch below) — `exec` replaces the shell image, so the `trap ... EXIT` cleaning up the buffer would never fire on the success path and every push would leak one file in $TMPDIR. The buffering copy's own exit status is checked (#1006 review finding): a copy that fails partway (disk full, an I/O error) after writing one or more complete ref lines would otherwise hand both the foreign hook and the guard a truncated-but-nonempty ref list — the guard's zero-ref refusal never fires on that, and a replayed commit on the ref that got cut off pushes through unchecked. Fail closed instead.\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\n{run_foreign}if [ -e \"$dir/{foreign_name}\" ]; then\n  run_foreign \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\n{run_foreign}if [ -e \"$dir/{foreign_name}\" ]; then\n  run_foreign \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// The shell function the wrapper runs a displaced hook through (#2499): a
/// shell script is sourced by a shell whose `$0` and arguments are exactly
/// what git gave the slot, so a hook that reads its own name (husky's stub
/// picks `.husky/<basename "$0">`) still finds it. Sourced, not passed to
/// `-c`, so a large hook does not meet the kernel's argument limit. A hook
/// that is not a shell script (another interpreter, a binary, no shebang)
/// runs from its own path as before and sees the foreign name.
const RUN_FOREIGN: &str = r#"run_foreign() {
  [ "$(head -c 2 "$dir/FOREIGN")" = '#!' ] || { "$dir/FOREIGN" "$@"; return $?; }
  shebang=$(sed -n '1s/^#![[:space:]]*//p' "$dir/FOREIGN")
  interp=${shebang%% *}
  rest=
  case "$shebang" in *' '*) rest=${shebang#* } ;; esac
  if [ "${interp##*/}" = env ]; then
    interp=${rest%% *}
    case "$rest" in *' '*) rest=${rest#* } ;; *) rest= ;; esac
  fi
  case "${interp##*/}" in
    sh|bash|dash|ksh|zsh) "$interp" $rest -c 'f=$1; shift; . "$f"' "$0" "$dir/FOREIGN" "$@" ;;
    *) "$dir/FOREIGN" "$@" ;;
  esac
}
"#;

/// The wrapper before #2499, which ran a displaced hook from its own path.
/// Kept only to recognise that code in repos already dispatched.
pub(super) fn legacy_hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (before #2499; recognised, never written)\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// True when `found` is `wrapper`, or differs from it only in the wording of
/// the lane's comment on line 2: the same code, installed by a build that
/// described it otherwise. Displacing that copy to the foreign name would make
/// it run the foreign name, itself.
pub(crate) fn is_this_wrapper(found: &[u8], wrapper: &str) -> bool {
    let code = |text: &[u8]| text.split(|&b| b == b'\n').skip(2).map(<[u8]>::to_vec).collect::<Vec<_>>();
    is_stale_lane_wrapper(found) && code(found) == code(wrapper.as_bytes())
}
