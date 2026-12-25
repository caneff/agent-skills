// The failure signature ADR 0003 rules a watch on a still-running job matches:
// the early wake. What a match means once the run has ended is that ADR's rule.
// Matched against a progress line (`<timestamp> <text>`) with `grep -P`.
// A line whose text opens, indentation aside, with a pass mark (✔ ✓ ok) never
// matches: a passing test title may say Error or Killed. Any other line
// matches on:
//   - Traceback, REJECTED, bad_alloc or Killed, anywhere in an unindented text
//     that does not open with pytest's `>` frame marker: an indented or
//     `>`-marked line is test source pytest echoes. The cost: a real Traceback
//     printed indented in nested output no longer wakes early;
//   - `not ok`, anywhere, indented or not: TAP subtests indent a real failure;
//   - `Error` or a `<name>Error:` that opens its text: mid-line it is often
//     benign log text;
//   - a ✖ that opens its text and names something, which the bare summary
//     header `✖ failing tests:` does not.
// An `rc=` never matches: job-run's own exit comes from `job-run --status`, so
// one in the output is an echo about some other command.
// The `(?![ \t])` after the blanks stops them backing off one, which would read
// an indented `Error` or ✖ text as opening with a blank.
export const SIGNATURE =
  '^(?!\\S+[ \\t]+(?:✔|✓|ok ))\\S+(?:[ \\t]+(?![ \\t])(?:.*not ok\\b|Error\\b|\\w+Error:|✖(?!\\s*(?:failing tests:)?\\s*$))|[ \\t](?![ \\t>]).*(?:Traceback|REJECTED|bad_alloc|Killed)\\b)'
