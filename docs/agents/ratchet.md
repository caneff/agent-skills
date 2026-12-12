# Exception-list ratchet

How a stricter check is adopted when the tree does not yet pass it (#2430):
the check is switched on with a list of the files exempt from it, and the list
only shrinks.

1. The check fails a file that breaks the rule and is not listed, and a listed
   path that no longer needs its entry.
2. One standing `ready-for-agent` ticket per repo removes one entry at a
   time. It is refiled only when none is open.
3. A repo runs one ratcheted rule at a time.

## Here: the file-size cap

- The rule and its exemptions: `tests/check-file-size.py`, run by
  `tests/file-size.test.sh`.
- The list: `tests/file-size-exceptions.txt`.
- The ticket: `tests/ratchet_ticket.py`, run by the `Deploy` line of
  `AGENTS.md` § End-to-end seam, after each merge.

A repo adopting a second rule retires the first: its list is empty and its
standing ticket closed.
