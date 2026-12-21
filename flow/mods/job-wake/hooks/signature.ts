// The failure signature ADR 0003 rules a watch on a still-running job matches:
// the early wake. What a match means once the run has ended is that ADR's rule.
// Matched against a progress line (`<timestamp> <text>`) with `grep -P` (#1894).
// A line whose text opens, indentation aside, with a pass mark (✔ ✓ ok) never
// matches, whatever it names: a passing test title may say Error or Killed.
// Any other line matches on:
//   - Traceback, REJECTED, bad_alloc or Killed, anywhere in an unindented text
//     that does not open with pytest's `>` frame marker. An indented or
//     `>`-marked line is test source that pytest echoes into the output
//     (#2373). The cost: a real Traceback or Killed printed indented inside
//     nested output no longer wakes early; the end-of-run wake still reports
//     the run's exit status, though not that line;
//   - `not ok`, anywhere, indented or not: TAP subtests indent a real failure;
//   - `Error` or a `<name>Error:` (`TypeError: x`) that opens its text. Mid-line
//     it is often benign log text (`skipped because it changed: Error: same`);
//   - a ✖ that opens its text and names something, which the bare summary
//     header `✖ failing tests:` does not.
// An `rc=` never matches: job-run's own exit comes from `job-run --status`, so
// one in the output is an echo about some other command.
// The `(?![ \t])` after the blanks stops them backing off one, which would read
// an indented `Error` or ✖ text as opening with a blank.
export const SIGNATURE =
  '^(?!\\S+[ \\t]+(?:✔|✓|ok ))\\S+(?:[ \\t]+(?![ \\t])(?:.*not ok\\b|Error\\b|\\w+Error:|✖(?!\\s*(?:failing tests:)?\\s*$))|[ \\t](?![ \\t>]).*(?:Traceback|REJECTED|bad_alloc|Killed)\\b)'
