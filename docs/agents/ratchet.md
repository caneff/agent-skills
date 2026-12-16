# Exception-list ratchet

How a stricter check is adopted when the tree does not yet pass it (#2430):
the check is switched on with a list of the files exempt from it, and the list
only shrinks, with the one exception in rule 1.

1. The check fails a file that breaks the rule and is not listed, and a listed
   path that no longer needs its entry. The list shrinks, except that a change
   crossing the cap may add one owed entry (a bare path) per file it pushes
   over. It may not add a kept-whole entry for that file. A file that is new
   or already over the cap passes a change that adds to it only when kept
   whole (`path # reason`).
2. One standing `ready-for-agent` ticket per repo is about one file: the
   first owed entry in list order, named in its title and body. It is refiled
   only when none is open.
3. Each ticket has two ways out: a sound split that deletes the entry, or the
   file kept whole with a written reason on its line (`path # reason`) naming
   the seam that was tried and the names that would have crossed it. A split
   only repoints callers to the piece that owns the name and gives a piece one
   entry point; anything larger means keep the file whole and file a design
   ticket.
4. The loop ends when no owed entry remains: only kept-whole entries, or none.
5. A repo runs one ratcheted rule at a time.

## Here: the file-size cap

- The rule and its exemptions: `tests/check-file-size.py`, run by
  `tests/file-size.test.sh`.
- The list: `tests/file-size-exceptions.txt`.
- The ticket: `tests/ratchet_ticket.py`, run by the `Deploy` line of
  `AGENTS.md` § End-to-end seam, after each merge.

A repo adopting a second rule retires the first: its list is empty and its
standing ticket closed.
