# Symptoms Chris reports

Read when Chris reports a symptom, before naming a cause, and before patching
a failure whose cause was patched once already. Promoted from the
weekly-retro inbox (`Memory/RULES.md`), Chris 2026-10-20.

**Read the repo's table first.** Before you diagnose, read the "When something breaks" table in the `AGENTS.md` of the repo the failure is in, where it has one. A row that matches your error text names the cause to check first; name that cause only once your own evidence shows it, as below.

The table is short, `| Error text | Cause |`, one row per error text the repo is known to produce. A row enters on the second occurrence of the same error text in that repo's friction-log entries (the lines naming that repo in any `docs/agents/friction-log.md`): whoever logs that second entry adds the row. It leaves in the change that fixes the cause, and the line under the table's heading says so, where the fixer reads it.

When Chris reports a symptom (an app misbehaving, a wrong colour, a missing sound, a box he did not expect), read the owning app's own log or setting first and name a cause only from what it shows; a cause not read from evidence is labelled a guess and not acted on, because each fix built on a guess costs him another round of trying it on his own machine.

When a check fails, or a friction entry recurs, for a cause already patched once by hand, fix that cause or ticket it before patching this instance again, because one-line instance fixes let the same break return. (Promoted from the weekly-retro inbox, Chris 2026-11-23.)
